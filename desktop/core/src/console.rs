//! The console's screens from the app's own package (`frontend/local`), with only
//! their data from the server. `docs/design/native-apps.md`.
//!
//! The phone's shell and the desktop's use it alike. What differs - where settings are
//! kept, how a window reaches a page of the server - is their [`Shell`].
//!
//! The screens run at an address of their own and ask for `/api/…` as they do in a
//! browser. This module answers that address: a file of the package, or the server's
//! answer to the same path. The session stays in the web view's cookie store, which
//! the server's own pages use too, so a sign-in on one of them is a sign-in here. No
//! script can read it: the cookies are added on the way out and taken off the answer.
//!
//! A screen the package does not hold, and a server that speaks another contract,
//! open from the server, as every screen did before.

use std::collections::{BTreeSet, HashSet};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::http::header::{
    HeaderName, HeaderValue, CACHE_CONTROL, CONNECTION, CONTENT_LENGTH, CONTENT_SECURITY_POLICY,
    CONTENT_TYPE, COOKIE, HOST, ORIGIN, REFERER, SET_COOKIE, TRANSFER_ENCODING,
};
use tauri::http::{HeaderMap, Method, Request, Response, StatusCode};
use tauri::webview::Cookie;
use tauri::{AppHandle, Manager, UriSchemeResponder, Url, WebviewWindow};

pub const SCHEME: &str = "agenticos-console";
/// Addresses that are requests to the shell and never screens.
const TO_SERVER: &str = "/-/server";
const UNREACHABLE: &str = "/-/unreachable";
const SET_COOKIE_PATH: &str = "/-/cookie";
/// What a script of the console may keep as a cookie. The session is not among them.
const SCRIPT_COOKIES: [&str; 2] = [LOCALE_COOKIE, "mcp_oauth_return"];
const LOCALE_COOKIE: &str = "NEXT_LOCALE";
const START_PATH: &str = "/api/public/console";
const CONNECT_TIMEOUT: Duration = Duration::from_secs(15);
/// Marks an answer the server never gave, which the page turns into a network error.
const UNREACHABLE_HEADER: &str = "x-agenticos-unreachable";

/// What an app supplies to have the package's screens in its windows.
pub trait Shell: Send + Sync {
    /// The server the app is connected to.
    fn server(&self, app: &AppHandle) -> Option<Url>;
    /// Keep what `server` last said for the next launch, if it is still the app's server.
    fn remember(&self, app: &AppHandle, server: &Url, known: Option<Known>) -> Result<(), String>;
    /// Whether the window with this label shows the console.
    fn is_console(&self, label: &str) -> bool;
    /// Open a page of the server in `window`.
    fn open(&self, window: &WebviewWindow, page: Url) -> Result<(), String>;
    /// The screens of `window` could not start without the server.
    fn unreachable(&self, window: &WebviewWindow) -> Result<(), String>;
}

/// The address the screens run at for `server`. Each server has one of its own, so a
/// page's storage, with drafts and messages waiting to leave, is never another's.
fn home(server: &Url) -> Option<Url> {
    let host: String = server
        .host_str()?
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '.' {
                c
            } else {
                '-'
            }
        })
        .collect();
    let port = server.port_or_known_default()?;
    Url::parse(&format!("{SCHEME}://{host}.{port}.{}/", server.scheme())).ok()
}

/// Marks settings other than the page was written with: its policy names old origins.
const CHANGED_HEADER: &str = "x-agenticos-changed";

/// What the build says about itself (`frontend/local/manifest.ts`).
#[derive(Deserialize)]
struct Manifest {
    contract: u32,
    locales: Vec<String>,
    /// `/agents/[id]`, without the locale.
    screens: Vec<String>,
    html: String,
}

impl Manifest {
    fn holds(&self, path: &str) -> bool {
        let mut rest = path.trim_matches('/');
        let first = rest.split('/').next().unwrap_or_default();
        if self.locales.iter().any(|locale| locale == first) {
            rest = rest[first.len()..].trim_matches('/');
        }
        let asked: Vec<&str> = rest.split('/').collect();
        rest.is_empty()
            || self.screens.iter().any(|screen| {
                let screen: Vec<&str> = screen.trim_matches('/').split('/').collect();
                screen.len() == asked.len()
                    && screen
                        .iter()
                        .zip(&asked)
                        .all(|(have, want)| have.starts_with('[') || have == want)
            })
    }
}

/// A server these screens can talk to, as it last answered. Kept between launches,
/// so the app opens on its own screens without asking first.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Known {
    server: Url,
    contract: u32,
    /// The origins a script may connect to: the API, its sockets, the collector.
    connect: BTreeSet<String>,
    /// Where a published artifact is framed from.
    artifacts: String,
}

#[derive(Deserialize)]
struct Start {
    contract: u32,
    config: StartConfig,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct StartConfig {
    api_url: Url,
    ws_url: Url,
    artifact_url: Url,
    diagnostics_url: Option<Url>,
}

impl Known {
    fn read(server: &Url, answer: &[u8]) -> Option<Self> {
        let start: Start = serde_json::from_slice(answer).ok()?;
        let origin = |url: &Url| url.origin().ascii_serialization();
        let StartConfig {
            api_url,
            ws_url,
            artifact_url,
            diagnostics_url,
        } = start.config;
        Some(Self {
            server: server.clone(),
            contract: start.contract,
            connect: [Some(&api_url), Some(&ws_url), diagnostics_url.as_ref()]
                .into_iter()
                .flatten()
                .map(origin)
                .collect(),
            artifacts: origin(&artifact_url),
        })
    }

    /// The policy of `frontend/src/lib/csp.ts`, for a page with no inline script.
    fn policy(&self) -> String {
        let connect: Vec<&str> = self.connect.iter().map(String::as_str).collect();
        format!(
            "default-src 'self'; script-src 'self'; worker-src 'self'; \
             style-src 'self' 'unsafe-inline'; img-src 'self' blob: data: https:; \
             media-src 'self' blob:; frame-src 'self' blob: {}/api/v1/artifact-content/; \
             font-src 'self' data:; connect-src 'self' ipc: http://ipc.localhost {}; \
             frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'",
            self.artifacts,
            connect.join(" "),
        )
    }
}

/// The web view's cookies for one server, held here while the package's screens are
/// open. Read from the store once, since every read of it stops the main thread.
struct Jar {
    server: Url,
    cookies: Vec<Cookie<'static>>,
}

impl Jar {
    fn header(&self, path: &str) -> Option<HeaderValue> {
        let now = tauri::webview::cookie::time::OffsetDateTime::now_utc();
        let sent: Vec<String> = self
            .cookies
            .iter()
            .filter(|cookie| cookie.secure() != Some(true) || self.server.scheme() == "https")
            .filter(|cookie| cookie.expires_datetime().map_or(true, |at| at > now))
            .filter(|cookie| {
                let scope = cookie.path().unwrap_or("/").trim_end_matches('/');
                path == scope
                    || path
                        .strip_prefix(scope)
                        .is_some_and(|rest| rest.starts_with('/'))
            })
            .map(|cookie| format!("{}={}", cookie.name(), cookie.value()))
            .collect();
        (!sent.is_empty())
            .then(|| HeaderValue::from_str(&sent.join("; ")).ok())
            .flatten()
    }

    /// Keep what the server set, or forget what it cleared. Answers with the cookie
    /// as the web view's store needs it, and whether it is still alive.
    fn keep(&mut self, header: &str) -> Option<(Cookie<'static>, bool)> {
        let mut cookie = Cookie::parse(header.to_owned()).ok()?;
        let host = self.server.host_str()?.to_owned();
        if cookie.domain().is_some_and(|domain| domain != host) {
            return None;
        }
        cookie.set_domain(host);
        if cookie.path().is_none() {
            cookie.set_path("/");
        }
        let now = tauri::webview::cookie::time::OffsetDateTime::now_utc();
        // An age wins over a date, and the store is given the date it comes to.
        if let Some(age) = cookie.max_age() {
            cookie.set_expires(now.saturating_add(age));
            cookie.set_max_age(None);
        }
        let alive = cookie.expires_datetime().map_or(true, |at| at > now);
        self.cookies
            .retain(|held| held.name() != cookie.name() || held.path() != cookie.path());
        if alive {
            self.cookies.push(cookie.clone());
        }
        Some((cookie, alive))
    }

    fn locale(&self) -> Option<&str> {
        self.cookies
            .iter()
            .find(|cookie| cookie.name() == LOCALE_COOKIE)
            .map(Cookie::value)
    }
}

pub struct Local {
    shell: Box<dyn Shell>,
    manifest: Option<Manifest>,
    files: HashSet<String>,
    jar: tauri::async_runtime::Mutex<Option<Jar>>,
    /// The server's own pages may have written the store since the jar was filled.
    /// A flag, since the main thread must not wait for a jar that waits for it.
    stale: AtomicBool,
    /// The windows showing a page of the server now, which writes the store itself.
    on_server: Mutex<BTreeSet<String>>,
    known: Mutex<Option<Known>>,
    /// This server's own console was asked for: stay there until another is chosen.
    stay: AtomicBool,
    client: Option<reqwest::Client>,
}

impl Local {
    /// Reads the package, where the system's web view can run it.
    ///
    /// Android's hands a request over without its body. On Windows and Linux the
    /// screens have not been tried, so they come from the server there too.
    pub fn load(app: &AppHandle, known: Option<Known>, shell: impl Shell + 'static) -> Self {
        let assets = app.asset_resolver();
        let files: HashSet<String> = assets
            .iter()
            .filter_map(|(name, _)| {
                name.trim_start_matches('/')
                    .strip_prefix("console/")
                    .map(|name| format!("/{name}"))
            })
            .collect();
        let manifest = (cfg!(any(target_os = "ios", target_os = "macos"))
            && files.contains("/manifest.json"))
        .then(|| assets.get("console/manifest.json".into()))
        .flatten()
        .and_then(|asset| match serde_json::from_slice(&asset.bytes) {
            Ok(manifest) => Some(manifest),
            Err(e) => {
                eprintln!("The packaged console cannot be read: {e}");
                None
            }
        });
        let client = reqwest::Client::builder()
            .connect_timeout(CONNECT_TIMEOUT)
            .redirect(reqwest::redirect::Policy::custom(|attempt| {
                let same = attempt.previous().first().is_some_and(|first| {
                    first.origin() == attempt.url().origin() && attempt.previous().len() < 5
                });
                if same {
                    attempt.follow()
                } else {
                    attempt.stop()
                }
            }))
            .build()
            .map_err(|e| eprintln!("The console has no connection: {e}"))
            .ok();
        Self {
            shell: Box::new(shell),
            manifest,
            files,
            jar: tauri::async_runtime::Mutex::new(None),
            stale: AtomicBool::new(true),
            on_server: Mutex::default(),
            known: Mutex::new(known),
            stay: AtomicBool::new(false),
            client,
        }
    }

    pub fn packaged(&self) -> bool {
        self.manifest.is_some() && self.client.is_some()
    }

    fn known(&self, server: &Url) -> Option<Known> {
        self.known
            .lock()
            .ok()?
            .clone()
            .filter(|known| &known.server == server)
    }

    /// The package's address for a page of `server`, when it holds that page.
    pub fn address(&self, server: &Url, page: &Url) -> Option<Url> {
        let manifest = self.manifest.as_ref().filter(|_| self.packaged())?;
        if self.stay.load(Ordering::SeqCst)
            || page.origin() != server.origin()
            || page.path() == "/"
            || !manifest.holds(page.path())
            || self.known(server)?.contract != manifest.contract
        {
            return None;
        }
        let mut here = home(server)?;
        here.set_path(page.path());
        here.set_query(page.query());
        here.set_fragment(page.fragment());
        Some(here)
    }

    /// Another server, or the same one afresh.
    pub fn reset(&self) {
        self.stay.store(false, Ordering::SeqCst);
        self.forget_cookies();
    }

    /// The server's own pages write the same store: read it again.
    fn forget_cookies(&self) {
        self.stale.store(true, Ordering::SeqCst);
    }

    /// A page finished loading in the window `label`. To be told of every one.
    pub fn loaded(&self, label: &str, url: &Url) {
        let Ok(mut on_server) = self.on_server.lock() else {
            return;
        };
        if url.scheme().starts_with("http") {
            on_server.insert(label.to_owned());
        } else {
            on_server.remove(label);
        }
        self.forget_cookies();
    }

    /// Whether the jar may be behind the store. It stays so while another window is on
    /// a page of the server: a session that page renews must not be renewed again here.
    fn outdated(&self) -> bool {
        let shared = self
            .on_server
            .lock()
            .map_or(true, |labels| !labels.is_empty());
        self.stale.swap(false, Ordering::SeqCst) || shared
    }
}

/// The same path on the server.
fn on_server(server: &Url, asked: &Url) -> Url {
    let mut url = server.clone();
    url.set_path(asked.path());
    url.set_query(asked.query());
    url.set_fragment(asked.fragment());
    url
}

/// `url` as a page of `server`, whether that server or the package shows it; `None` for
/// a page of anywhere else.
pub fn server_page(server: &Url, url: &Url) -> Option<Url> {
    if url.scheme() == SCHEME {
        let ours = home(server)?.host_str() == url.host_str();
        return ours.then(|| on_server(server, url));
    }
    (url.origin() == server.origin()).then(|| url.clone())
}

/// What to do with a page the web view is about to open.
#[derive(Debug, PartialEq)]
pub enum Turn {
    Open,
    Instead(Url),
    Unreachable,
}

/// Every full page load passes here, whichever page asked for it: a sign-in that ends
/// on the server comes back to the package, a screen the package lacks goes the other way.
pub fn turn(local: &Local, server: Option<&Url>, url: &Url) -> Turn {
    let Some(server) = server else {
        return Turn::Open;
    };
    if url.scheme() != SCHEME {
        return local.address(server, url).map_or(Turn::Open, Turn::Instead);
    }
    // Another server's screens, left in the history.
    if home(server).map_or(true, |here| here.host_str() != url.host_str()) {
        return Turn::Instead(server.clone());
    }
    let path = url.path();
    if path == UNREACHABLE {
        return Turn::Unreachable;
    }
    if path == TO_SERVER {
        local.stay.store(true, Ordering::SeqCst);
        let to = url.query_pairs().find(|(name, _)| name == "to");
        let page = to
            .and_then(|(_, to)| home(server)?.join(&to).ok())
            .filter(|page| page.scheme() == SCHEME && page.host_str() == url.host_str());
        return Turn::Instead(page.map_or_else(|| server.clone(), |page| on_server(server, &page)));
    }
    let frame_or_file = path.starts_with("/api/") && !path.starts_with("/api/oauth/");
    let held = local.manifest.as_ref().is_some_and(|m| m.holds(path));
    if frame_or_file || held {
        Turn::Open
    } else {
        Turn::Instead(on_server(server, url))
    }
}

/// Learn whether `server` speaks to this package, for the next page it opens.
pub fn probe(app: &AppHandle, server: Url) {
    if !app.state::<Local>().packaged() {
        return;
    }
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let local = app.state::<Local>();
        let Some(client) = local.client.clone() else {
            return;
        };
        let mut url = server.clone();
        url.set_path(START_PATH);
        let Ok(answer) = client.get(url).send().await else {
            return;
        };
        let status = answer.status();
        if let Ok(body) = answer.bytes().await {
            learn(&app, &server, status, &body);
        }
    });
}

/// Whether the server says something new.
fn learn(app: &AppHandle, server: &Url, status: StatusCode, body: &[u8]) -> bool {
    let known = match status {
        StatusCode::OK => Known::read(server, body),
        // A release from before the packaged console.
        StatusCode::NOT_FOUND => None,
        // A proxy or a restart says nothing about the server's version.
        _ => return false,
    };
    let local = app.state::<Local>();
    let Ok(mut held) = local.known.lock() else {
        return false;
    };
    if *held == known || local.shell.server(app).as_ref() != Some(server) {
        return false;
    }
    held.clone_from(&known);
    if let Err(e) = local.shell.remember(app, server, known) {
        eprintln!("Could not remember the console: {e}");
    }
    true
}

fn answer(status: StatusCode, content_type: &str, body: impl Into<Vec<u8>>) -> Response<Vec<u8>> {
    let mut response = Response::new(body.into());
    *response.status_mut() = status;
    if let Ok(value) = HeaderValue::from_str(content_type) {
        response.headers_mut().insert(CONTENT_TYPE, value);
    }
    response
        .headers_mut()
        .insert(CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}

fn refuse(status: StatusCode) -> Response<Vec<u8>> {
    answer(status, "text/plain", Vec::new())
}

/// A write must come from the console itself. The cookies are added here whoever asks,
/// so a framed document an agent wrote would otherwise write as the person.
fn from_console(here: &Url, method: &Method, headers: &HeaderMap) -> bool {
    let named = |name| headers.get(name).and_then(|value| value.to_str().ok());
    let origin = here.as_str().trim_end_matches('/');
    let here = |value: &str| {
        value
            .strip_prefix(origin)
            .is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
    };
    match (named(ORIGIN), named(REFERER)) {
        (Some(origin), _) => here(origin),
        (None, Some(referer)) => here(referer),
        (None, None) => method == Method::GET || method == Method::HEAD,
    }
}

/// Everything the package's screens load.
pub fn serve(
    app: &AppHandle,
    label: &str,
    request: Request<Vec<u8>>,
    responder: UriSchemeResponder,
) {
    let Ok(url) = Url::parse(&request.uri().to_string()) else {
        return responder.respond(refuse(StatusCode::BAD_REQUEST));
    };
    let local = app.state::<Local>();
    if !local.shell.is_console(label) || !local.packaged() {
        return responder.respond(refuse(StatusCode::NOT_FOUND));
    }
    if local.files.contains(url.path()) {
        return responder.respond(file(app, url.path()));
    }
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        responder.respond(dynamic(&app, &url, request).await);
    });
}

fn file(app: &AppHandle, path: &str) -> Response<Vec<u8>> {
    let Some(asset) = app.asset_resolver().get(format!("console{path}")) else {
        return refuse(StatusCode::NOT_FOUND);
    };
    answer(StatusCode::OK, &asset.mime_type, asset.bytes)
}

async fn dynamic(app: &AppHandle, url: &Url, request: Request<Vec<u8>>) -> Response<Vec<u8>> {
    let local = app.state::<Local>();
    let Some(server) = local.shell.server(app) else {
        return refuse(StatusCode::NOT_FOUND);
    };
    let Some(here) = home(&server).filter(|here| here.host_str() == url.host_str()) else {
        return refuse(StatusCode::NOT_FOUND);
    };
    if !from_console(&here, request.method(), request.headers()) {
        return refuse(StatusCode::FORBIDDEN);
    }
    if url.path() == SET_COOKIE_PATH && request.method() == Method::POST {
        return script_cookie(app, &server, request.body()).await;
    }
    let screen = request.method() == Method::GET
        && !url.path().starts_with("/api/")
        && local.manifest.as_ref().is_some_and(|m| m.holds(url.path()));
    if screen {
        page(app, &server).await
    } else {
        forward(app, &server, url, request).await
    }
}

/// Any window of the console: they share one cookie store.
fn console(app: &AppHandle) -> Result<WebviewWindow, String> {
    let shell = &app.state::<Local>().shell;
    app.webview_windows()
        .into_iter()
        .find_map(|(label, window)| shell.is_console(&label).then_some(window))
        .ok_or_else(|| "The app has no window.".to_owned())
}

/// Run `with` on the cookies of `server`, read from the web view the first time.
async fn with_jar<T>(app: &AppHandle, server: &Url, with: impl FnOnce(&mut Jar) -> T) -> T {
    let local = app.state::<Local>();
    let mut held = local.jar.lock().await;
    if local.outdated() || held.as_ref().map(|jar| &jar.server) != Some(server) {
        let window = console(app);
        // The answer comes from the main thread, which must not be a worker's wait.
        let cookies = tauri::async_runtime::spawn_blocking(move || {
            window.and_then(|window| window.cookies().map_err(|e| e.to_string()))
        })
        .await
        .map_err(|e| e.to_string())
        .and_then(|cookies| cookies)
        .unwrap_or_else(|e| {
            eprintln!("Could not read the session: {e}");
            Vec::new()
        });
        let host = server.host_str();
        *held = Some(Jar {
            server: server.clone(),
            cookies: cookies
                .into_iter()
                .filter(|cookie| cookie.domain() == host)
                .collect(),
        });
    }
    with(held.as_mut().expect("filled above"))
}

/// Keep cookies in the jar and in the web view's store, in that order: a request that
/// follows the answer already carries them.
async fn keep(app: &AppHandle, server: &Url, headers: Vec<String>) {
    if headers.is_empty() {
        return;
    }
    let kept: Vec<_> = with_jar(app, server, |jar| {
        headers.iter().filter_map(|h| jar.keep(h)).collect()
    })
    .await;
    let window = console(app);
    let stored = tauri::async_runtime::spawn_blocking(move || {
        let window = window?;
        for (cookie, alive) in kept {
            if alive {
                window.set_cookie(cookie)
            } else {
                window.delete_cookie(cookie)
            }
            .map_err(|e| e.to_string())?;
        }
        Ok::<(), String>(())
    })
    .await;
    if let Err(e) = stored.map_err(|e| e.to_string()).and_then(|kept| kept) {
        eprintln!("Could not keep the session: {e}");
    }
}

async fn script_cookie(app: &AppHandle, server: &Url, body: &[u8]) -> Response<Vec<u8>> {
    let header = String::from_utf8_lossy(body).into_owned();
    let allowed =
        Cookie::parse(header.as_str()).is_ok_and(|cookie| SCRIPT_COOKIES.contains(&cookie.name()));
    if !allowed {
        return refuse(StatusCode::FORBIDDEN);
    }
    keep(app, server, vec![header]).await;
    refuse(StatusCode::NO_CONTENT)
}

fn escaped(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('"', "&quot;")
        .replace('<', "&lt;")
}

/// The one document every screen starts from.
async fn page(app: &AppHandle, server: &Url) -> Response<Vec<u8>> {
    let local = app.state::<Local>();
    let (Some(manifest), Some(known)) = (local.manifest.as_ref(), local.known(server)) else {
        return refuse(StatusCode::NOT_FOUND);
    };
    let locale = with_jar(app, server, |jar| jar.locale().map(str::to_owned)).await;
    let head = format!(
        r#"<meta name="agenticos-server" content="{}"><meta name="agenticos-locale" content="{}"></head>"#,
        escaped(&server.origin().ascii_serialization()),
        escaped(&locale.unwrap_or_default()),
    );
    let mut response = answer(
        StatusCode::OK,
        "text/html; charset=utf-8",
        manifest.html.replacen("</head>", &head, 1),
    );
    if let Ok(policy) = HeaderValue::from_str(&known.policy()) {
        response
            .headers_mut()
            .insert(CONTENT_SECURITY_POLICY, policy);
    }
    response
}

/// Headers that belong to one connection, or to the browser's idea of where it is.
fn is_ours(name: &HeaderName) -> bool {
    [
        HOST,
        COOKIE,
        ORIGIN,
        REFERER,
        CONNECTION,
        CONTENT_LENGTH,
        TRANSFER_ENCODING,
    ]
    .contains(name)
        || name.as_str().starts_with("sec-fetch-")
}

async fn forward(
    app: &AppHandle,
    server: &Url,
    asked: &Url,
    request: Request<Vec<u8>>,
) -> Response<Vec<u8>> {
    let Some(client) = app.state::<Local>().client.clone() else {
        return refuse(StatusCode::SERVICE_UNAVAILABLE);
    };
    let (parts, body) = request.into_parts();
    let mut headers: HeaderMap = parts
        .headers
        .iter()
        .filter(|(name, _)| !is_ours(name))
        .map(|(name, value)| (name.clone(), value.clone()))
        .collect();
    // As the server's own page would have asked.
    let origin = server.origin().ascii_serialization();
    if let Ok(origin) = HeaderValue::from_str(&origin) {
        headers.insert(ORIGIN, origin);
    }
    headers.insert("sec-fetch-site", HeaderValue::from_static("same-origin"));
    headers.insert("sec-fetch-dest", HeaderValue::from_static("empty"));
    if let Some(cookies) = with_jar(app, server, |jar| jar.header(asked.path())).await {
        headers.insert(COOKIE, cookies);
    }
    let answered = client
        .request(parts.method, on_server(server, asked))
        .headers(headers)
        .body(body)
        .send()
        .await;
    let answered = match answered {
        Ok(answered) => answered,
        Err(e) => return unreachable(&e),
    };

    let status = answered.status();
    let set: Vec<String> = answered
        .headers()
        .get_all(SET_COOKIE)
        .iter()
        .filter_map(|value| value.to_str().ok().map(str::to_owned))
        .collect();
    let headers: HeaderMap = answered
        .headers()
        .iter()
        .filter(|(name, _)| !is_ours(name) && *name != SET_COOKIE)
        .map(|(name, value)| (name.clone(), value.clone()))
        .collect();
    keep(app, server, set).await;
    let body = match answered.bytes().await {
        Ok(body) => body,
        Err(e) => return unreachable(&e),
    };
    let changed = asked.path() == START_PATH && learn(app, server, status, &body);
    let mut response = Response::new(body.to_vec());
    *response.status_mut() = status;
    *response.headers_mut() = headers;
    if changed {
        response
            .headers_mut()
            .insert(CHANGED_HEADER, HeaderValue::from_static("1"));
    }
    response
}

fn unreachable(error: &reqwest::Error) -> Response<Vec<u8>> {
    eprintln!("console: {}", error.to_string().replace('\n', " "));
    let mut response = refuse(StatusCode::GATEWAY_TIMEOUT);
    response
        .headers_mut()
        .insert(UNREACHABLE_HEADER, HeaderValue::from_static("1"));
    response
}

/// Act on `turn` for a page load the window `label` was asked for. Whether to let it
/// through.
pub fn on_navigation(app: &AppHandle, label: &str, url: &Url) -> bool {
    let local = app.state::<Local>();
    let to = match turn(&local, local.shell.server(app).as_ref(), url) {
        Turn::Open => return true,
        Turn::Instead(to) => Some(to),
        Turn::Unreachable => None,
    };
    let (handle, label) = (app.clone(), label.to_owned());
    // The refused load has to be over before the next one starts.
    let next = app.run_on_main_thread(move || {
        let Some(window) = handle.get_webview_window(&label) else {
            return;
        };
        let local = handle.state::<Local>();
        let opened = match to {
            Some(to) if to.scheme() == SCHEME => {
                local.forget_cookies();
                window.navigate(to).map_err(|e| e.to_string())
            }
            Some(to) => local.shell.open(&window, to),
            None => local.shell.unreachable(&window),
        };
        if let Err(e) = opened {
            eprintln!("Could not open the console: {e}");
        }
    });
    if let Err(e) = next {
        eprintln!("Could not open the console: {e}");
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(value: &str) -> Url {
        Url::parse(value).unwrap()
    }

    fn known(contract: u32) -> Known {
        let start = format!(
            r#"{{"contract":{contract},"config":{{"apiUrl":"https://api.acme.test/","wsUrl":"wss://api.acme.test","artifactUrl":"https://pages.acme.test","oauthProviders":[]}}}}"#
        );
        Known::read(&url("https://acme.test/"), start.as_bytes()).unwrap()
    }

    struct Nowhere;

    impl Shell for Nowhere {
        fn server(&self, _: &AppHandle) -> Option<Url> {
            None
        }
        fn remember(&self, _: &AppHandle, _: &Url, _: Option<Known>) -> Result<(), String> {
            Ok(())
        }
        fn is_console(&self, _: &str) -> bool {
            true
        }
        fn open(&self, _: &WebviewWindow, _: Url) -> Result<(), String> {
            Ok(())
        }
        fn unreachable(&self, _: &WebviewWindow) -> Result<(), String> {
            Ok(())
        }
    }

    fn local(known: Option<Known>) -> Local {
        Local {
            shell: Box::new(Nowhere),
            manifest: Some(Manifest {
                contract: 1,
                locales: vec!["en".into(), "pl".into()],
                screens: vec!["/chat".into(), "/kb".into(), "/agents/[id]".into()],
                html: "<head></head>".into(),
            }),
            files: HashSet::new(),
            jar: tauri::async_runtime::Mutex::new(None),
            stale: AtomicBool::new(true),
            on_server: Mutex::default(),
            known: Mutex::new(known),
            stay: AtomicBool::new(false),
            client: Some(reqwest::Client::new()),
        }
    }

    fn asked(local: &Local, page: &str) -> Turn {
        turn(local, Some(&url("https://acme.test/")), &url(page))
    }

    #[test]
    fn a_page_the_package_holds_leaves_the_server_and_keeps_its_address() {
        let local = local(Some(known(1)));
        assert_eq!(
            asked(&local, "https://acme.test/pl/chat?id=1#end"),
            Turn::Instead(url(
                "agenticos-console://acme.test.443.https/pl/chat?id=1#end"
            ))
        );
        // `kb` is a screen and not a language.
        assert!(matches!(
            asked(&local, "https://acme.test/kb"),
            Turn::Instead(_)
        ));
        for elsewhere in [
            "https://acme.test/login",
            "https://acme.test/",
            "https://other.test/chat",
            "https://acme.test/agents/1/edit",
        ] {
            assert_eq!(asked(&local, elsewhere), Turn::Open, "{elsewhere}");
        }
    }

    #[test]
    fn every_server_has_an_address_of_its_own() {
        let of = |server| home(&url(server)).unwrap().to_string();
        assert_eq!(
            of("http://10.0.0.2:3000/"),
            "agenticos-console://10.0.0.2.3000.http/"
        );
        assert_eq!(
            of("http://[::1]:3000/"),
            "agenticos-console://---1-.3000.http/"
        );
        assert_ne!(of("https://acme.test/"), of("http://acme.test/"));
        let local = local(Some(known(1)));
        assert_eq!(
            asked(&local, "agenticos-console://second.test.443.https/chat"),
            Turn::Instead(url("https://acme.test/"))
        );
    }

    #[test]
    fn an_unknown_or_different_server_keeps_its_own_console() {
        for known in [None, Some(known(2))] {
            assert_eq!(asked(&local(known), "https://acme.test/chat"), Turn::Open);
        }
        let other = local(Some(known(1)));
        let second = url("https://second.test/");
        assert_eq!(
            turn(&other, Some(&second), &url("https://second.test/chat")),
            Turn::Open
        );
    }

    #[test]
    fn a_screen_the_package_lacks_opens_from_the_server() {
        let local = local(Some(known(1)));
        assert_eq!(
            asked(
                &local,
                "agenticos-console://acme.test.443.https/pl/login?returnTo=%2Fchat"
            ),
            Turn::Instead(url("https://acme.test/pl/login?returnTo=%2Fchat"))
        );
        assert_eq!(
            asked(&local, "agenticos-console://acme.test.443.https/agents/7"),
            Turn::Open
        );
        // A framed file is not a page.
        assert_eq!(
            asked(
                &local,
                "agenticos-console://acme.test.443.https/api/files/7"
            ),
            Turn::Open
        );
    }

    #[test]
    fn a_refused_contract_stays_on_the_server_instead_of_coming_back() {
        let local = local(Some(known(1)));
        assert_eq!(
            asked(
                &local,
                "agenticos-console://acme.test.443.https/-/server?to=%2Fpl%2Fchat"
            ),
            Turn::Instead(url("https://acme.test/pl/chat"))
        );
        assert_eq!(asked(&local, "https://acme.test/pl/chat"), Turn::Open);
        local.reset();
        assert!(matches!(
            asked(&local, "https://acme.test/pl/chat"),
            Turn::Instead(_)
        ));
        // The address is the page's to write, the server is not.
        assert_eq!(
            asked(
                &local,
                "agenticos-console://acme.test.443.https/-/server?to=https%3A%2F%2Fevil.test%2Fchat"
            ),
            Turn::Instead(url("https://acme.test/"))
        );
    }

    #[test]
    fn the_jar_sends_a_cookie_where_it_belongs_until_the_server_clears_it() {
        let mut jar = Jar {
            server: url("https://acme.test/"),
            cookies: Vec::new(),
        };
        assert_eq!(jar.header("/api/me"), None);
        let (kept, alive) = jar
            .keep("access=one; Path=/; Max-Age=900; HttpOnly; Secure")
            .unwrap();
        assert!(alive);
        assert_eq!(kept.http_only(), Some(true), "a script must not read it");
        assert_eq!(kept.domain(), Some("acme.test"));
        jar.keep("access=two; Path=/; HttpOnly").unwrap();
        jar.keep("narrow=1; Path=/api/auth").unwrap();
        assert_eq!(jar.header("/api/me").unwrap(), "access=two");
        assert_eq!(jar.header("/api/authors").unwrap(), "access=two");
        assert_eq!(jar.header("/api/auth/me").unwrap(), "access=two; narrow=1");
        assert!(!jar.keep("access=; Path=/; Max-Age=0").unwrap().1);
        assert_eq!(jar.header("/api/me"), None);
        assert!(jar.keep("stray=1; Domain=evil.test").is_none());
    }

    #[test]
    fn the_jar_is_read_again_while_another_window_is_on_the_server() {
        let local = local(None);
        assert!(local.outdated());
        assert!(!local.outdated());
        let here = home(&url("https://acme.test/")).unwrap();
        local.loaded("main", &here);
        assert!(local.outdated());
        assert!(!local.outdated());
        local.loaded("blobby", &url("https://acme.test/desktop/blobby"));
        assert!(local.outdated());
        assert!(local.outdated(), "its page renews the session by itself");
        local.loaded("blobby", &here);
        assert!(local.outdated());
        assert!(!local.outdated());
    }

    #[test]
    fn a_page_is_the_servers_wherever_it_is_shown() {
        let server = url("https://acme.test/");
        let chat = url("https://acme.test/pl/chat?id=1");
        for shown in [
            chat.as_str(),
            "agenticos-console://acme.test.443.https/pl/chat?id=1",
        ] {
            assert_eq!(server_page(&server, &url(shown)), Some(chat.clone()));
        }
        for elsewhere in [
            "https://other.test/pl/chat",
            "agenticos-console://other.test.443.https/pl/chat",
            "tauri://localhost/index.html",
        ] {
            assert_eq!(server_page(&server, &url(elsewhere)), None, "{elsewhere}");
        }
    }

    #[test]
    fn a_secure_cookie_stays_off_plain_http() {
        let mut jar = Jar {
            server: url("http://10.0.0.2:3000/"),
            cookies: Vec::new(),
        };
        jar.keep("access=one; Secure").unwrap();
        assert_eq!(jar.header("/api/me"), None);
    }

    #[test]
    fn only_the_console_writes_through_the_shell() {
        let headers = |name: HeaderName, value: &str| {
            HeaderMap::from_iter([(name, HeaderValue::from_str(value).unwrap())])
        };
        let post = Method::POST;
        let here = home(&url("https://acme.test/")).unwrap();
        assert!(from_console(
            &here,
            &post,
            &headers(REFERER, "agenticos-console://acme.test.443.https/pl/chat")
        ));
        assert!(from_console(
            &here,
            &post,
            &headers(ORIGIN, "agenticos-console://acme.test.443.https")
        ));
        assert!(!from_console(&here, &post, &headers(ORIGIN, "null")));
        assert!(!from_console(
            &here,
            &post,
            &headers(
                REFERER,
                "agenticos-console://acme.test.443.https.evil.test/"
            )
        ));
        assert!(!from_console(&here, &post, &HeaderMap::new()));
        assert!(from_console(&here, &Method::GET, &HeaderMap::new()));
        assert!(!from_console(&here, &Method::GET, &headers(ORIGIN, "null")));
    }

    #[test]
    fn the_policy_names_the_servers_origins_and_allows_no_inline_script() {
        let policy = known(1).policy();
        assert!(policy.contains("script-src 'self';"));
        assert!(policy.contains("https://api.acme.test wss://api.acme.test;"));
        assert!(policy.contains("https://pages.acme.test/api/v1/artifact-content/;"));
        assert!(Known::read(&url("https://acme.test/"), b"<html>").is_none());
    }
}

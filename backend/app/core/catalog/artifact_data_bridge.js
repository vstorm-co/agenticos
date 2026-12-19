function agenticosDataBridge(window, document, config) {
  "use strict";
  // The page side of a bound artifact's data (#1974). The console fetches the
  // bindings as the viewer and posts them here; this page never reaches the
  // network. `config` is `{n, live, names, initial?}`: the nonce the console
  // matches its replies on, whether to ask at all, the binding names the page
  // declares and, for a page served with its data, `initial` - `[name, binding]`
  // pairs answered at load. Later answers (a refresh) are still posted. It also
  // carries `actions` (#1976): true only for the page viewer's own address, where
  // `run` may ask the console to start a declared workflow, and where the page works
  // in the App task open beside it (#3712): `onTask`, `saveTask`, `chooseFiles`,
  // `removeFile` and `openFile`. An action may also name one of the page's agent's
  // subagents (#3898): its run's events carry its `questions` and `results`. And
  // `form`: true only for a public link's or an embed's address of a version that
  // declares a form, where `submit` asks the parent to send values to it.
  // Timers go through `window` so a test can drive them.
  var FIRST_RESEND_MS = 100;
  var LONGEST_RESEND_MS = 2000;
  var GIVE_UP_MS = 10000;

  var parent = window.parent;
  var names = config.names;
  var n = config.n;
  var asking = config.live === true && parent !== window;
  var listeners = [];
  var subscribes = false;
  var answered = false;
  var last = null;
  var settle;
  var resendTimer = null;
  var giveUpTimer = null;
  var delay = FIRST_RESEND_MS;

  var data = new Promise(function (resolve) { settle = resolve; });

  function unavailable() {
    return {
      status: "unavailable", records: [], fields: {}, truncated: false,
      limit: null, count: 0
    };
  }

  // `defineProperty` rather than assignment, so a name such as `__proto__` is
  // an own key of the answer and never its prototype.
  function put(target, name, value) {
    Object.defineProperty(target, name, {
      value: value, enumerable: true, writable: true, configurable: true
    });
  }

  function shaped(bindings) {
    var out = {};
    var given = bindings !== null && typeof bindings === "object" ? bindings : {};
    for (var i = 0; i < names.length; i++) {
      var name = names[i];
      var value = Object.prototype.hasOwnProperty.call(given, name) ? given[name] : null;
      put(out, name, value !== null && typeof value === "object" ? value : unavailable());
    }
    return out;
  }

  function deliver(value) {
    last = value;
    settle(value); // a no-op after the first: `data` is the first answer
    for (var i = 0; i < listeners.length; i++) listeners[i](value);
  }

  function ready() {
    parent.postMessage({ type: "agenticos:ready", n: n, subscribes: subscribes }, "*");
  }

  function stopAsking() {
    if (resendTimer !== null) window.clearTimeout(resendTimer);
    if (giveUpTimer !== null) window.clearTimeout(giveUpTimer);
    resendTimer = null;
    giveUpTimer = null;
  }

  function resend() {
    ready();
    resendTimer = window.setTimeout(resend, delay);
    delay = Math.min(delay * 2, LONGEST_RESEND_MS);
  }

  function onData(fn) {
    listeners.push(fn);
    if (!subscribes) {
      subscribes = true;
      // Once, so the console learns it may refresh this page in place.
      if (asking) ready();
    }
    if (last !== null) fn(last);
  }

  // Actions: `run` posts a request, never a start. The console - which owns the
  // frame, the person and the version - decides, and answers with run events under
  // this nonce, from the parent only. Without `actions` it rejects before posting. Rejections are codes: `unavailable`,
  // `unknown_action`, `invalid_input` (no `problems` from here).
  var runnable = config.actions === true && parent !== window;
  var runs = {};
  var runListeners = [];
  var lastId = 0;

  function runResult(message) {
    return {
      status: String(message.status),
      output_text: typeof message.output_text === "string" ? message.output_text : null,
      output_structured:
        message.output_structured !== null && typeof message.output_structured === "object"
          ? message.output_structured : null,
      error_message: typeof message.error_message === "string" ? message.error_message : null,
      paused: message.paused === true,
      run_path: typeof message.run_path === "string" ? message.run_path : null,
      // An App task's run: the files it delivered, by id and name (`openFile` opens one).
      task_id: typeof message.task_id === "string" ? message.task_id : null,
      files: Array.isArray(message.files) ? message.files.map(fileOf) : [],
      delivering: message.delivering === true,
      delivery_error:
        typeof message.delivery_error === "string" ? message.delivery_error : null,
      // An agent's run (#3898): what it asks - the person answers in the console, beside
      // the page - and the names of the files it presented, which the console opens.
      questions: Array.isArray(message.questions) ? message.questions.map(questionOf) : [],
      results: Array.isArray(message.results) ? message.results.map(resultOf) : []
    };
  }

  function questionOf(item) {
    var given = item !== null && typeof item === "object" ? item : {};
    return {
      question: String(given.question),
      header: typeof given.header === "string" ? given.header : null,
      options: Array.isArray(given.options) ? given.options.map(function (option) {
        var named = option !== null && typeof option === "object" ? option : {};
        return {
          label: String(named.label),
          description: typeof named.description === "string" ? named.description : null
        };
      }) : [],
      multi_select: given.multi_select === true
    };
  }

  function resultOf(item) {
    var given = item !== null && typeof item === "object" ? item : {};
    return {
      id: String(given.id),
      name: String(given.name),
      size: typeof given.size === "number" ? given.size : 0
    };
  }

  function fileOf(item) {
    var given = item !== null && typeof item === "object" ? item : {};
    return {
      id: String(given.id),
      name: String(given.name),
      content_type: String(given.content_type),
      size: typeof given.size === "number" ? given.size : 0
    };
  }

  function run(action, input) {
    if (!runnable) {
      return Promise.reject(new Error("unavailable"));
    }
    // Before this document has loaded the console cannot tell it from the one the
    // frame showed before it, whose request it may still be answering.
    if (document.readyState !== "complete") {
      return Promise.reject(new Error("not_ready"));
    }
    if (typeof action !== "string" || action === "") {
      return Promise.reject(new Error("unknown_action"));
    }
    var given = input === undefined ? {} : input;
    if (given === null || typeof given !== "object" || Array.isArray(given)) {
      return Promise.reject(new Error("invalid_input"));
    }
    lastId += 1;
    var id = "r" + lastId;
    return new Promise(function (resolve, reject) {
      runs[id] = { action: action, resolve: resolve, reject: reject };
      try {
        parent.postMessage(
          { type: "agenticos:run", n: n, id: id, action: action, input: given }, "*"
        );
      } catch (error) {
        delete runs[id];
        reject(new Error("invalid_input"));
      }
    });
  }

  function onRun(fn) {
    runListeners.push(fn);
    return function () {
      var at = runListeners.indexOf(fn);
      if (at !== -1) runListeners.splice(at, 1);
    };
  }

  if (runnable) {
    window.addEventListener("message", function (event) {
      var message = event.data;
      if (event.source !== parent || message === null || typeof message !== "object") return;
      if (message.type !== "agenticos:run-event" || message.n !== n) return;
      if (typeof message.id !== "string" || !Object.prototype.hasOwnProperty.call(runs, message.id)) return;
      var pending = runs[message.id];
      if (message.event === "rejected") {
        delete runs[message.id];
        var failure = new Error(typeof message.reason === "string" ? message.reason : "rejected");
        // `invalid_input` says what did not fit: [{field, kind}], as plain strings.
        if (Array.isArray(message.problems)) {
          failure.problems = message.problems.map(function (item) {
            return { field: String(item && item.field), kind: String(item && item.kind) };
          });
        }
        pending.reject(failure);
        return;
      }
      if (message.event !== "progress") return;
      var result = runResult(message);
      var progress = runResult(message);
      progress.id = message.id;
      progress.action = pending.action;
      progress.finished = message.finished === true;
      // `settled`: the console stopped following a paused run - resolve with its
      // last projection (paused, not finished) rather than never. A task's run that
      // finished resolves once its files are saved, so `files` is what it delivered.
      var settled = (progress.finished && !progress.delivering) || message.settled === true;
      if (settled) delete runs[message.id];
      for (var k = 0; k < runListeners.length; k++) runListeners[k](progress);
      if (settled) pending.resolve(result);
    });
  }

  // The form: `submit` posts values to the parent - the public page or the embed
  // document - which sends them to the form the version declares and answers with a
  // code under this nonce, from the parent only. Without `form` it rejects before
  // posting. Resolves `{status: "sent"}`; rejects `unavailable`, `not_ready`,
  // `invalid_input` (with `problems` when the form named them), `busy`,
  // `rate_limited` or `failed`.
  var submittable = config.form === true && parent !== window;
  var submits = {};
  var lastSubmitId = 0;

  function submit(values) {
    if (!submittable) return Promise.reject(new Error("unavailable"));
    if (document.readyState !== "complete") return Promise.reject(new Error("not_ready"));
    if (values === null || typeof values !== "object" || Array.isArray(values)) {
      return Promise.reject(new Error("invalid_input"));
    }
    lastSubmitId += 1;
    var id = "s" + lastSubmitId;
    return new Promise(function (resolve, reject) {
      submits[id] = { resolve: resolve, reject: reject };
      try {
        parent.postMessage({ type: "agenticos:submit", n: n, id: id, values: values }, "*");
      } catch (error) {
        delete submits[id];
        reject(new Error("invalid_input"));
      }
    });
  }

  if (submittable) {
    window.addEventListener("message", function (event) {
      var message = event.data;
      if (event.source !== parent || message === null || typeof message !== "object") return;
      if (message.type !== "agenticos:submit-result" || message.n !== n) return;
      if (typeof message.id !== "string" || !Object.prototype.hasOwnProperty.call(submits, message.id)) return;
      var pending = submits[message.id];
      delete submits[message.id];
      if (message.status === "sent") {
        pending.resolve({ status: "sent" });
        return;
      }
      var failure = new Error(typeof message.status === "string" ? message.status : "failed");
      if (Array.isArray(message.problems)) {
        failure.problems = message.problems.map(function (item) {
          return { field: String(item && item.field), kind: String(item && item.kind) };
        });
      }
      pending.reject(failure);
    });
  }

  // The App task: a snapshot the console posts - `{id, title, status, revision,
  // destination, state, state_version, can_continue, inputs, results}`, or null when
  // no task is open - and requests answered under this nonce, from the parent only.
  // Nothing here reaches the network or names where a file is kept: the console does
  // each request as the person, who chooses every file a page is given.
  var taskListeners = [];
  var taskKnown = false;
  var lastTask = null;
  var saidHello = false;
  var taskRequests = {};
  var lastTaskId = 0;

  function hello() {
    parent.postMessage({ type: "agenticos:task-hello", n: n }, "*");
  }

  function onTask(fn) {
    // A public link or an embed works in no task: it hears so once, and nothing after.
    if (!runnable) {
      fn(null);
      return function () {};
    }
    taskListeners.push(fn);
    if (!saidHello) {
      saidHello = true;
      hello();
      // The console forgets who listens each time the frame loads, which may come after
      // this hello: one more once the page has loaded, as the data bridge does.
      if (document.readyState !== "complete") window.addEventListener("load", hello);
    }
    if (taskKnown) fn(lastTask);
    return function () {
      var at = taskListeners.indexOf(fn);
      if (at !== -1) taskListeners.splice(at, 1);
    };
  }

  function askTask(op, fields) {
    if (!runnable) return Promise.reject(new Error("unavailable"));
    if (document.readyState !== "complete") return Promise.reject(new Error("not_ready"));
    lastTaskId += 1;
    var id = "t" + lastTaskId;
    return new Promise(function (resolve, reject) {
      taskRequests[id] = { resolve: resolve, reject: reject };
      try {
        parent.postMessage(
          Object.assign({ type: "agenticos:task-request", n: n, id: id, op: op }, fields), "*"
        );
      } catch (error) {
        delete taskRequests[id];
        reject(new Error("invalid"));
      }
    });
  }

  function named(value) {
    return typeof value === "string" && value !== "";
  }

  function saveTask(state, options) {
    if (state === null || typeof state !== "object" || Array.isArray(state)) {
      return Promise.reject(new Error("invalid"));
    }
    return askTask("save", { state: state, confirmed: !!(options && options.confirmed) });
  }

  function chooseFiles(field, options) {
    if (!named(field)) return Promise.reject(new Error("invalid"));
    var multiple = !!(options && options.multiple);
    return askTask("choose", { field: field, multiple: multiple }).then(function (files) {
      return Array.isArray(files) ? files.map(fileOf) : [];
    });
  }

  function removeFile(id) {
    if (!named(id)) return Promise.reject(new Error("unknown_file"));
    return askTask("remove", { file: id });
  }

  function openFile(id, options) {
    if (!named(id)) return Promise.reject(new Error("unknown_file"));
    return askTask("open", { file: id, download: !!(options && options.download) });
  }

  if (runnable) {
    window.addEventListener("message", function (event) {
      var message = event.data;
      if (event.source !== parent || message === null || typeof message !== "object") return;
      if (message.n !== n) return;
      if (message.type === "agenticos:task") {
        taskKnown = true;
        lastTask = message.task !== null && typeof message.task === "object" ? message.task : null;
        for (var i = 0; i < taskListeners.length; i++) taskListeners[i](lastTask);
        return;
      }
      if (message.type !== "agenticos:task-reply" || typeof message.id !== "string") return;
      if (!Object.prototype.hasOwnProperty.call(taskRequests, message.id)) return;
      var pending = taskRequests[message.id];
      delete taskRequests[message.id];
      if (message.ok === true) pending.resolve(message.value === undefined ? null : message.value);
      else pending.reject(new Error(typeof message.reason === "string" ? message.reason : "failed"));
    });
  }

  // Joined onto what the platform script already put there (`map`, `followUp`,
  // `canFollowUp`), which is a frozen object, so it is replaced rather than extended.
  window.agenticos = Object.freeze(
    Object.assign({}, window.agenticos, {
      data: data, onData: onData, run: run, onRun: onRun, submit: submit,
      onTask: onTask, saveTask: saveTask, chooseFiles: chooseFiles,
      removeFile: removeFile, openFile: openFile
    })
  );

  // Answered at load: the server wrote the data in, so there is nothing to wait
  // for. Names are only ever own keys of the answer (`put`), whatever they are.
  var injected = Array.isArray(config.initial);
  if (injected) {
    var given = {};
    for (var j = 0; j < config.initial.length; j++) {
      var pair = config.initial[j];
      if (Array.isArray(pair) && typeof pair[0] === "string") put(given, pair[0], pair[1]);
    }
    answered = true;
    deliver(shaped(given));
  } else if (!asking) {
    deliver(shaped({}));
  }
  if (!asking) return;

  window.addEventListener("message", function (event) {
    var message = event.data;
    if (event.source !== parent || message === null || typeof message !== "object") return;
    if (message.type !== "agenticos:data" || message.n !== n) return;
    if (!answered) {
      answered = true;
      stopAsking();
    }
    deliver(shaped(message.bindings));
  });

  // The console forgets the handshake each time the frame loads, and that load
  // comes after this script asked - often after it was answered and stopped.
  // One more ready once the page has loaded tells the console again whether it
  // listens. Once, without restarting the backoff; and also after the give-up,
  // since a late answer is still delivered. Not when the page had loaded before
  // this ran: then no frame load follows this ready.
  if (document.readyState !== "complete") {
    var saidLoaded = false;
    window.addEventListener("load", function () {
      if (saidLoaded) return;
      saidLoaded = true;
      ready();
    });
  }

  if (injected) return;
  giveUpTimer = window.setTimeout(function () {
    stopAsking();
    if (!answered) deliver(shaped({}));
  }, GIVE_UP_MS);
  resend();
}

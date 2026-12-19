# HTTP files

Use this capability to work with a remote file in a project sandbox without
passing bytes or credentials through chat. Choose a sandboxd project and bind
a Vault HTTP credential restricted to the file service's HTTPS origins. Choose
Bearer or token. The server supplies the header and refuses redirects.

## Receive

Configure a fixed download folder ending in a slash. Provide one filename or
a batch of up to 32, with optional non-secret query parameters and SHA-256.
Each download needs an accurate Content-Length and identity encoding.
The uploader checks project capacity and writes 8 MiB parts. A batch uses up
to four concurrent GETs. A timeout, connection error, HTTP 408, 500, 502,
503 or 504 permits two retries. Results follow input order. For a manual
retry, include only failures.

Project members can see downloaded files. By default the runner removes
its own inputs under temporary/ when it closes, including a failure or a
pause for approval. Keep any work to be reviewed in outputs/. Use
temporary=false for a deliberate, retained copy in uploads/. A killed worker
or a lost grant can prevent cleanup. Check temporary/ after such incidents.

## Return

Configure a fixed HTTPS endpoint accepting the multipart field file.
Leave it empty to disable sending. By default, each upload asks for approval
of the filename under outputs/ and its SHA-256. In web chat, an authorised
user's **Approve everything** consent can cover uploads in that chat without
a separate click for each file. The server still checks the digest on a
temporary disk snapshot before sending those exact bytes in one streaming
multipart POST. Allow space for that snapshot. Destination limits still
apply. The tool never automatically retries a POST. Check the remote receipt
before filing or retrying.

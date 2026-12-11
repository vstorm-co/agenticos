# convert.markdown_to_email

Turns Markdown - a rich text cell, an agent's answer - into an email body. A
mail client cannot load an image from a console address, so each image the
text shows from a table (`/api/tables/<table>/media/<image>`) or from a
knowledge base document (`picture:<id>`) is read as the run's principal and
attached to the message inline, named in the HTML by `cid:`. The table's grants
or the knowledge base's read rule apply as they would in the console; an image
the run cannot read fails the step with `EMAIL_IMAGE_NOT_FOUND`. Any other
image address, such as a public `https://` one, is left as it is written. An
image shown twice is attached once.

The output is in the shape Microsoft Graph takes a message in: bind `body` and
`attachments` into the `message` of `integration.outlook_mail.send_mail` or
`create_draft`. `html` is the same body on its own. Graph refuses a request
over 4 MB, so images adding up to more than 3 MiB fail with
`EMAIL_IMAGES_TOO_LARGE`. Raw HTML in the Markdown is escaped, never passed on.

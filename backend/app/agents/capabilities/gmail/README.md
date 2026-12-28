# Gmail

Calls the product API through a connected account. Each operation is declared
in `services/integrations/catalog.py` and reused by workflow nodes. Personal
accounts resolve from the run's person; organization accounts are bound by id.
Tokens stay in the vault. Writes require interactive approval.

For long conversations, read a thread with `format=metadata` and a comma-separated
`metadataHeaders` list, then read a selected message. Both reads accept `fields`
to request a partial response. Omitting the query keeps Gmail's full response.

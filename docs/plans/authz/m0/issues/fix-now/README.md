# Fix now (12)

Live bugs: a real user gets a wrong answer today, and no milestone fixes them
sooner. File them now and fix each in its own PR. A fix flips the matrix cases
pinned as `suspicious` for that finding to the new expected answer in the same PR;
every milestone after it must then preserve the new answer.

| Finding | One line | Pair with |
|---|---|---|
| F-103 | A member deactivated mid-run keeps vault key and plan credential access | F-616 |
| F-209 | A keyed run regains app-admin power in project tools | (F-210 waits for M2) |
| F-240 | A departed page owner's run edits the page and gets unconsented data | |
| F-331 | Setting automatic channel participation always fails on a real database | unblocks F-206 |
| F-501 | The coding agent hands its bound API key to any runner | duplicate of #2239 |
| F-616 | A deactivated member's run still searches others' project chats | F-103 |
| F-631 | A phone call keeps a revoked app-admin flag | F-107 also removes it |
| F-921 | A removed member keeps their direct resource grants | |
| F-931 | An impersonating admin can make the member leave the organization | |
| F-941 | A personal knowledge base stays usable after its owner leaves the org | |
| F-942 | `/rag` write routes refuse a Viewer holding an edit grant | |
| F-951 | A routine whose creator lost run access is never disabled | |

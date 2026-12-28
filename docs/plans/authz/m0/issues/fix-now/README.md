# Fix now (13)

Live bugs: a real user gets a wrong answer today, and no milestone fixes them
sooner. File them now and fix each in its own commit. A fix flips the matrix cases
pinned as `suspicious` for that finding to the new expected answer in the same
change; every milestone after it must then preserve the new answer.

All but F-501 are fixed in one PR, `fix/authz-m0-fix-now`, with one commit per
cause (F-103 and F-616 share one). F-501 duplicates #2239 and is left to it.

| Finding (issue) | One line | Pair with |
|---|---|---|
| F-103 (#3863) | A member deactivated mid-run keeps vault key and plan credential access | F-616 |
| F-209 (#3864) | A keyed run regains app-admin power in project tools | (F-210 waits for M2) |
| F-240 (#3865) | A departed page owner's run edits the page and gets unconsented data | |
| F-331 (#3862) | Setting automatic channel participation always fails on a real database | unblocks F-206 |
| F-501 (#2239) | The coding agent hands its bound API key to any runner | duplicate of #2239 |
| F-616 (#3866) | A deactivated member's run still searches others' project chats | F-103 |
| F-631 (#3867) | A phone call keeps a revoked app-admin flag | F-107 also removes it |
| F-921 (#3868) | A removed member keeps their direct resource grants | |
| F-931 (#3869) | An impersonating admin can make the member leave the organization | |
| F-941 (#3870) | A personal knowledge base stays usable after its owner leaves the org | |
| F-942 (#3871) | `/rag` write routes refuse a Viewer holding an edit grant | |
| F-951 (#3872) | A routine whose creator lost run access is never disabled | |
| F-981 (#3941) | A web run whose last call a key approved is never continued or ended | fixed (key_decided mark + stranded sweep) |

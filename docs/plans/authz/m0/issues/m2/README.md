# Fixed by M2: migrate construction sites (15)

Each is a place that builds a caller's context its own way, mostly the 2026-12-04
pattern "the request accepts the app admin bypass, the queued work refuses
later". M2 moves every site behind `principals.py` and applies the decision: a
live surface carries what its credential holds; deferred work and channel turns use
the member role, and a request that queues such work checks without the bypass and
refuses at once. Fix them in the M2 PR for their area, not by hand before it,
unless one becomes urgent.

| Finding (issue) | M2 area PR | One line |
|---|---|---|
| F-101 (#3873) | commands / cleanup | Subject-less contexts built directly; one with role "owner" |
| F-102 (#3874) | routines/triggers, workflows | Accepted through the bypass, refused by the queued job |
| F-105 (#3875) | any | Docstring names two publisher-fallback setters; there are four |
| F-106 (#3876) | channels/voice (web chat socket) | A live socket drops is_app_admin |
| F-107 (#3877) | all deferred-work sites | Deferred work carries the bypass (also fixes F-631, F-210) |
| F-108 (#3973) | all deferred-work sites (API keys) | Work a deployment-admin token queued carries the bypass |
| F-204 (#3878) | routines/triggers (or #3433) | Standing consent accepted through the bypass, dropped at fire |
| F-206 (#3879) | channels/voice | Auto participation enabled through the bypass, analysis refused |
| F-210 (#3880) | routines/triggers | Keyed run compares key vs user-row is_app_admin |
| F-646 (#3881) | all | Deferred sites without the flag have no comment saying why |
| F-901 (#3882) | any (API keys) | Key issued with scopes only the bypass grants; never usable | fixed (M5) |
| F-922 (#3883) | channels/voice | A stranger runs as the binding creator, a linked member as themselves |
| F-923 (#3884) | channels/voice | Widget published through the bypass, visitor turns refused |
| F-952 (#3885) | routines/triggers | Routine created through the bypass, every fire refused |
| F-972 (#3942) | integrations | Binding an application credential does not re-read the membership | fixed (M5) |

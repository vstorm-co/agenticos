"""Authorization: who acts, and (from later milestones) what they may do.

`PrincipalService` builds every named principal: the `AuthContext` a request, a
key, a job, a fire, a workflow step, a public surface, a continuation or an agent
acting as itself runs with. Modules inside the package are package-internal.
"""

from app.services.authz.principals import PrincipalService

__all__ = ["PrincipalService"]

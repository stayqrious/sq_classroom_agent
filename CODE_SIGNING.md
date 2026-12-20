# Code signing policy

StayQrious Classroom is applying for Windows signing through the
[SignPath Foundation](https://signpath.org/terms). This repository does not claim
acceptance. Earlier releases are unsigned. Check the individual release notes
and Windows signature before installing.

The following credit applies only to Windows releases explicitly marked as
Foundation-signed after acceptance.

> Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

On those releases Windows displays **SignPath Foundation** as the publisher.
StayQrious maintains the agent and provides support. Apple Developer ID signing
and the agent's update-manifest signature are separate.

## People and approvals

Roles refer to the [repository's access groups](https://github.com/stayqrious/sq_classroom_agent/settings/access)
and [organization owners](https://github.com/orgs/stayqrious/people?query=role%3Aowner).

| Role | Who is responsible |
| --- | --- |
| Authors | Repository collaborators with Write, Maintain or Admin access |
| Reviewers | Maintainers and administrators other than the change author |
| Approvers | Organization owners explicitly assigned as approvers in the SignPath project |

Require MFA on GitHub and SignPath. Require review before merging a pull request,
including build script, workflow and dependency changes. An approver must inspect
the source revision, checks, artifact and metadata and approve each signing request
in SignPath. The CI token may submit requests only.

## What we sign

Only the project's Windows installer built from reviewed main by GitHub-hosted
runners qualifies. The workflow submits the exact Actions artifact from the same
run. It cannot accept an external file or an arbitrary artifact ID for SignPath.
The project signs no standalone dependency, upstream binary or third-party tool.
See [release controls](RELEASE.md) and the [privacy policy](PRIVACY.md).

Contact the school privately for support. Report suspected misuse of a Foundation
certificate to [support@signpath.io](mailto:support@signpath.io). Maintainers must
help investigate complaints and suspend affected releases pending review.

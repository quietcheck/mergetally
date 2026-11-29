# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's
private vulnerability reporting instead: open the repository's **Security**
tab and choose **Report a vulnerability**. Only the maintainers can see the
report.

Useful details: the version or commit you used, what you expected, what
happened, and the smallest workflow that shows it. Please leave out tokens and
private repository data.

## Supported versions

Only the newest release gets fixes.

## Scope

mergetally reads the repository it runs in through the GitHub REST API, with
GET requests only, and writes a job summary and a JSON file. Problems of
particular interest: a token or secret reaching the log, the summary or the
JSON file; any request that is not a GET or goes to a host other than the
GitHub API; and a report that says `APPROVED` when the data does not show an
approval.

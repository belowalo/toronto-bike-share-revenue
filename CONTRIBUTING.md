# Contributing

Thanks for helping improve the Toronto Bike Share paid-ride pilot, its data pipeline and public dashboard. Please follow the Code of Conduct.

## Before starting

Read the README for the project scope, data sources, assumptions and reproduction steps. For a bug, open an issue with expected and actual behavior, steps to reproduce, and relevant versions or logs. Discuss substantial changes first. Do not post secrets, personal information or vulnerability details in a public issue.

## Develop and test

Use Python 3.13 in a virtual environment and install requirements.txt. The README documents pipeline, report and dashboard commands; a full backfill requires several GB. Run `python -m unittest discover -s tests -v` and relevant reproduction steps before opening a pull request. Describe anything you could not run.

## Submit a change

Work on a focused branch and open a pull request explaining the problem, approach, tests and limitations. Include screenshots for visual changes when useful. Update tests and documentation with behavior changes. For data or analysis changes, identify the source and period, explain assumptions, and check the effect on counts, rejected rows and published outputs.

Keep raw downloads, staging data, databases, credentials and other generated or private files out of Git. Preserve source attribution and respect the applicable source licences, including the Open Government Licence - Toronto. Use small, non-sensitive fixtures for tests.

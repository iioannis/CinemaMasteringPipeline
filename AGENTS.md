# Cinema Mastering Pipeline

Work in this Git checkout. On Ioannis's PC it is C:\Users\ii872\workspace\CinemaMasteringPipeline. Keep source out of the live installation and never edit packaged files directly.

Each logical change gets its own descriptive commit. Stage only the intended files. Preserve unrelated edits and local configuration. Run relevant tests. A local commit on main invokes .githooks/post-commit to build, test, push and deploy. Check its output because Git does not propagate post-commit failures. Retry with python manage.py sync after correcting an error. Never force push. Do not push private media, logs, settings, keys or dashboard data.

For each release use python manage.py release X.Y.Z with a higher semantic version. The release commit updates version stamps and the hook publishes the annotated vX.Y.Z tag. Verify the installed REVISION and dashboard. Use the Git repository and its existing hook for subsequent updates. Do not produce extraction archives for normal development.

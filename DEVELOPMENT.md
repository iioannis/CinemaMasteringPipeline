# Local development

Open C:\Users\ii872\workspace\CinemaMasteringPipeline in a local Codex or editor session. Edit the source checkout only. Git for Windows, Python on PATH, and the Windows .NET Framework compiler are required. Install Node to include dashboard tests. Keep your installed FFmpeg, MKVToolNix, VapourSynth and other video utilities.

The installer sets origin to https://github.com/iioannis/CinemaMasteringPipeline.git and configures core.hooksPath locally. Use Git Credential Manager when prompted. Do not paste credentials into the project. The first push expects an empty repository or compatible history. A rejected publish leaves the commit local. Review any existing history before reconciling it.

## Normal workflow

Commit each completed change on main. The post-commit hook builds a clean snapshot of HEAD, runs tests and compiles two Windows launchers, then pushes main and reachable annotated tags atomically. A successful push triggers local deployment. Git does not undo a commit if its post-commit hook fails. Read the result in the terminal. Avoid simultaneous commits or deployments. After a failure, correct the cause and run python manage.py sync.

Use python manage.py release 1.5.2 for the next release after 1.5.1. Start with a clean checkout. Ordinary commits keep the existing release tag in place. Use python manage.py check to test HEAD, python manage.py package to build under dist without deploying, python manage.py deploy to install HEAD without publishing, and python manage.py stop to stop this installation. If you clone again, run git config core.hooksPath .githooks and copy config.example.json to config.json for local use.

## Windows installation

The target is C:\Video Editing Utils\CinemaMasteringPipeline. CinemaMasteringPipeline.exe starts the dashboard. CinemaCLI.exe accepts cinema.py commands. These launchers use the Python interpreter recorded during the build. The deployment starts the dashboard in the background at http://127.0.0.1:8766. Its console log is dashboard-data/server.log. Do not start a second copy.

Close any older unmanaged dashboard before the first deployment. Later updates wait for active dashboard jobs, stop the managed server, retain configuration and dashboard data, and start the replacement. CLI encodes outside the dashboard are unmanaged. Wait for them to finish before deploying. If startup fails the program attempts to restore the previous installation. Previous program directories remain alongside the installation. They may include settings and must stay private. Preserve the movie library and _CinemaOutput folders.

Compare git rev-parse HEAD with the file REVISION in the installation. Check git ls-remote origin refs/heads/main to confirm publication. A new clone does not inherit local hooks or private settings.

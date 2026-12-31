# Version display and update check

**Why:** nothing in the app said which version is running, and code that is pulled but not restarted looks
the same as code that is live. Approved in conversation.

- Side menu, bottom: the running version, "Restart to finish updating" when the code on disk is newer, and
  a link when a newer release is out. The last two only for admins.
- Settings: the same, with a switch for the weekly update check (off by default) and **Check now**.
- The API docs show the version too.

## Rules

- The version is read once at startup, so it is what is running, not what is on disk.
- In a git checkout it is the last release tag plus the number of merged changes since and the commit.
  Without git it is the `RELEASE` constant, which is raised in the commit that is tagged.
- The app may run as another user than the one who owns the files, which git refuses unless told it is safe.
- The update check asks GitHub's public API for the latest release and sends nothing about this
  installation. It is off by default because the app shouldn't contact outside services unasked.
- Nothing is downloaded or installed.

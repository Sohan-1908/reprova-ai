# 0005: Accounts

Date: 2026-12-31. Status: accepted.

The blueprint starts with "the user signs in" and asks that people cannot open each other's work. Until now
the app had one user and no login.

| Decision | Reason |
|---|---|
| A name and a password in the app's own database | The app runs on one computer. An email address or a sign-in service would need the internet and a public address |
| `scrypt` from Python's standard library, 32 MB and about 0.1 seconds per try | Slow to guess, and no new dependency |
| A random token in an `HttpOnly`, `SameSite=Strict` cookie; the database keeps only its hash | Scripts on a page cannot read it, other sites cannot send it, and a copy of the database does not let anyone in. Signing out deletes it on the server |
| The first account is open to whoever starts the app, and takes over what is already there | There is nobody yet who could allow it. Work from before accounts must not be lost |
| Later accounts are added by someone who is signed in | A local tool has no use for open registration |
| A workspace and an uploaded dataset have an owner. Everything else leads to its workspace | One place (`app/api/access.py`) decides for every route, so a new route cannot forget half of the rule |
| Something of another person is "not found", not "forbidden" | The answer does not say that it exists |
| Downloaded catalog data belongs to everyone | It is public, and 30 MB does not have to be kept twice |
| A lost password is set with a script on the computer itself | Whoever can run it can open the database anyway |

**Limits**

- The app still only listens on this computer, without HTTPS. Accounts keep people apart who share it; they do not
  make it safe to put on a network.
- There are no roles and no sharing of a workspace.
- Whoever has the computer's user account can read the database and all files in `storage/`.
- The AI key and its daily limit are shared.
- Ten wrong passwords for a name block it for 15 minutes. The count is in memory, so a restart clears it, and
  someone on the computer can block another person's name this way.

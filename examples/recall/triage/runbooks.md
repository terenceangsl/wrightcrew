# Runbooks (synthetic example), one per alert type

## RB-impossible-travel: impossible travel sign-in alert
Two sign-ins for one account from places too far apart for the time between them, on any app, phone or laptop.
Check the VPN egress list for each region first, then ask the account owner; revoke the sessions if neither explains it.
Write the outcome in the case, with who confirmed it, the time it took and every source that was read, so the next shift can follow the same path without asking again.

## RB-mass-download: mass download alert
One user downloads more than 500 files from the document store in an hour.
Compare with the user's 30-day baseline and look for an approved migration ticket.

## RB-new-admin: new admin group member alert
An account joins an admin group outside a change window.
Confirm a change ticket; if there is none, remove the membership and open an incident.

## RB-encoded-powershell: encoded PowerShell command alert
A process starts PowerShell with an encoded command line.
Copy the full command line from the process record, with its parent and its user.
Decode it in the sandbox; scripts the IT team runs are listed on the allow page. If it runs, the host is isolated.
Write the outcome in the case, with who confirmed it, the time it took and every source that was read, so the next shift can follow the same path without asking again.

## RB-phish-report: user-reported suspicious email
Pull the headers, open the links in the sandbox, and search for other recipients of the same email. If a link ran on a host, that host is isolated.

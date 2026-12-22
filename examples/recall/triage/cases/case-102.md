---
name: CASE-102
entity: host ws-0412
technique: encoded powershell
verdict: true positive: a downloader stager, host isolated
confirmed_by: lead-1
time: 2026-03-07
---
Assessment of a synthetic alert for the example profile. The analyst pulled the sign-in log, the process tree and the proxy log for the hour around the alert, compared them with the last month, wrote down each step and the time it took, and attached the notes to the ticket for the next shift to read. The duty manager read the notes the same evening, asked two questions, and both answers went into the ticket as well.

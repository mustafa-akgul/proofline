# Case CASE-RISK-213113 (version 1)

**Status:** PENDING_REVIEW  
**Entity under review:** ACC-N2678416925470323109  
**Risk category:** suspicious-signin (upstream score 0.75, rule-based)  
**Authorized scope:** ACC-N2678416925470323109

> This package assembles evidence for a human reviewer. It makes no legal finding, does not declare any party guilty of anything, and triggers no external action.

## Summary of verified claims

- **C-001** (observation): Sign-in LGN-213113 on 2020-02-06 came from RO. Before it, ACC-N2678416925470323109 had 33 successful sign-ins from 1 country, none of them from RO.
- **C-002** (observation): ACC-N2678416925470323109 signed in from PL (LGN-212971) and then from RO (LGN-213113) 1 minute later.
- **C-003** (observation): 11 failed attempts on ACC-N2678416925470323109 came in the day before sign-in LGN-213113, which used a network the account had not signed in from before.

## Findings

| Finding | Status | Evidence records |
|---|---|---|
| Sign-in from a country new to the account | confirmed | 2 |
| Two countries within a few hours | confirmed | 2 |
| Failed attempts before a sign-in from a new network | confirmed | 15 |

## Evidence matrix

| Claim | Kind | Evidence | By kind | Key records |
|---|---|---|---|---|
| C-001 | observation | 2 | country_history 1, signin 1 | signins:LGN-213113, agg:country_history:ACC-N2678416925470323109:2020-02-06T08:46:23.349Z:PL |
| C-002 | observation | 2 | signin 2 | signins:LGN-212971, signins:LGN-213113 |
| C-003 | observation | 15 | network_history 3, signin 12 | signins:LGN-213113, signins:LGN-206080, signins:LGN-206199, signins:LGN-206376, signins:LGN-206474 ... |

## Verification

- Draft round 1: 3 claims drafted, 3 verified, 0 rejected.

## Timeline (analysis window)

| Date | Event | Detail | Evidence |
|---|---|---|---|
| 2020-02-06T06:33:19.840Z | Signed in LGN-205439 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0003 |
| 2020-02-06T06:33:31.939Z | Signed in LGN-205444 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0004 |
| 2020-02-06T06:34:00.013Z | Signed in LGN-205460 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0005 |
| 2020-02-06T06:34:28.949Z | Signed in LGN-205475 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0006 |
| 2020-02-06T06:36:56.551Z | Signed in LGN-205587 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0007 |
| 2020-02-06T06:42:37.502Z | Signed in LGN-205850 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0008 |
| 2020-02-06T06:43:20.619Z | Signed in LGN-205873 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0009 |
| 2020-02-06T06:43:37.678Z | Signed in LGN-205883 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0010 |
| 2020-02-06T06:46:36.025Z | Signed in LGN-206042 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0011 |
| 2020-02-06T06:47:13.751Z | Failed attempt LGN-206080 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0012 |
| 2020-02-06T06:48:17.201Z | Signed in LGN-206120 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0013 |
| 2020-02-06T06:49:56.631Z | Failed attempt LGN-206199 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0014 |
| 2020-02-06T06:50:36.286Z | Signed in LGN-206232 | PL, AS500878, mobile, Chrome Mobile WebView | EV-0015 |
| 2020-02-06T06:53:09.291Z | Signed in LGN-206353 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0016 |
| 2020-02-06T06:53:40.962Z | Failed attempt LGN-206376 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0017 |
| 2020-02-06T06:54:48.664Z | Signed in LGN-206428 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0018 |
| 2020-02-06T06:55:40.828Z | Failed attempt LGN-206474 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0019 |
| 2020-02-06T06:57:36.452Z | Signed in LGN-206565 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0020 |
| 2020-02-06T06:58:00.950Z | Failed attempt LGN-206586 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0021 |
| 2020-02-06T07:02:43.183Z | Signed in LGN-206864 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0022 |
| 2020-02-06T07:03:43.665Z | Signed in LGN-206932 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0023 |
| 2020-02-06T07:06:42.692Z | Signed in LGN-207086 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0024 |
| 2020-02-06T07:32:58.227Z | Signed in LGN-208388 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0025 |
| 2020-02-06T07:33:51.455Z | Failed attempt LGN-208437 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0026 |
| 2020-02-06T07:36:04.591Z | Signed in LGN-208554 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0027 |
| 2020-02-06T07:46:55.089Z | Signed in LGN-209223 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0028 |
| 2020-02-06T07:50:31.445Z | Signed in LGN-209416 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0029 |
| 2020-02-06T07:52:21.363Z | Failed attempt LGN-209511 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0030 |
| 2020-02-06T07:54:20.861Z | Failed attempt LGN-209631 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0031 |
| 2020-02-06T07:55:56.929Z | Signed in LGN-209737 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0032 |
| 2020-02-06T07:56:02.375Z | Signed in LGN-209742 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0033 |
| 2020-02-06T08:04:16.819Z | Signed in LGN-210246 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0034 |
| 2020-02-06T08:05:04.988Z | Signed in LGN-210310 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0035 |
| 2020-02-06T08:13:57.916Z | Signed in LGN-210887 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0036 |
| 2020-02-06T08:21:37.374Z | Failed attempt LGN-211419 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0037 |
| 2020-02-06T08:34:32.542Z | Signed in LGN-212214 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0038 |
| 2020-02-06T08:36:23.290Z | Signed in LGN-212342 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0039 |
| 2020-02-06T08:37:27.961Z | Signed in LGN-212416 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0040 |
| 2020-02-06T08:38:18.511Z | Failed attempt LGN-212469 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0041 |
| 2020-02-06T08:39:19.210Z | Signed in LGN-212538 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0042 |
| 2020-02-06T08:39:46.924Z | Signed in LGN-212586 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0043 |
| 2020-02-06T08:40:55.249Z | Signed in LGN-212667 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0044 |
| 2020-02-06T08:44:25.199Z | Signed in LGN-212971 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0045 |
| 2020-02-06T08:44:50.557Z | Failed attempt LGN-213010 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0046 |
| 2020-02-06T08:46:23.349Z | Signed in LGN-213113 | RO, AS500061, mobile, Chrome Mobile | EV-0002 |
| 2020-02-06T08:48:59.338Z | Signed in LGN-213263 | RO, AS500061, mobile, Chrome Mobile | EV-0047 |
| 2020-02-06T08:51:15.720Z | Failed attempt LGN-213411 | PL, AS500894, mobile, Chrome Mobile | EV-0048 |
| 2020-02-06T09:01:30.337Z | Signed in LGN-214132 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0049 |
| 2020-02-06T09:01:58.056Z | Signed in LGN-214165 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0050 |
| 2020-02-06T09:07:03.812Z | Signed in LGN-214498 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0051 |
| 2020-02-06T09:13:52.780Z | Failed attempt LGN-214972 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0052 |
| 2020-02-06T09:16:18.629Z | Signed in LGN-215112 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0053 |
| 2020-02-06T09:16:41.140Z | Signed in LGN-215137 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0054 |
| 2020-02-06T09:18:50.263Z | Signed in LGN-215271 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0055 |
| 2020-02-06T09:25:08.360Z | Failed attempt LGN-215711 | PL, AS500894, mobile, Chrome Mobile WebView | EV-0056 |
| 2020-02-06T09:35:18.844Z | Signed in LGN-216430 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0057 |
| 2020-02-06T09:45:02.456Z | Failed attempt LGN-217132 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0058 |
| 2020-02-06T10:23:14.295Z | Signed in LGN-219763 | PL, AS205727, mobile, Chrome Mobile WebView | EV-0059 |

## Countries of earlier successful sign-ins

| Country | Sign-ins | First | Last |
|---|---|---|---|
| PL | 33 | 2020-02-06 | 2020-02-06 |

## Missing evidence and uncertainty

- The records show where a sign-in came from, not who made it. Travel, a VPN or a new mobile network can look the same

## Audit

19 audit records, chain valid: True, head `858f435e668263f4...`

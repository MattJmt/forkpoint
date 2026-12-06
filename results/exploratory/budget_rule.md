# Exploratory (post-hoc): the budget signal on the held-out set

Written after the held-out labels and scores were seen; NOT the pre-registered result (see docs/protocol.md).
Frozen configuration throughout except the budget weight; variant (c) also disables the rule that suppresses the
budget candidate when the passing run's attempt ran out of budget too.

| suite | variant | n | top-3 hits | top-3 rate | Wilson 95% |
|---|---|---|---|---|---|
| a3 | frozen | 17 | 9 | 53% | 31%–74% |
| a3 | no suppression (rule change only) | 17 | 10 | 59% | 36%–78% |
| a3 | budget 5.0 | 17 | 9 | 53% | 31%–74% |
| a3 | budget 5.0 + no suppression | 17 | 11 | 65% | 41%–83% |
| a3 | rule-sum (pre-registered ablation) | 17 | 9 | 53% | 31%–74% |
| a3 | rule-sum + no suppression | 17 | 10 | 59% | 36%–78% |
| a4 | frozen | 12 | 4 | 33% | 14%–61% |
| a4 | no suppression (rule change only) | 12 | 6 | 50% | 25%–75% |
| a4 | budget 5.0 | 12 | 5 | 42% | 19%–68% |
| a4 | budget 5.0 + no suppression | 12 | 7 | 58% | 32%–81% |
| a4 | rule-sum (pre-registered ablation) | 12 | 5 | 42% | 19%–68% |
| a4 | rule-sum + no suppression | 12 | 7 | 58% | 32%–81% |

Per pair (a4): label, cause, top 3 under each variant

| pair | label | cause | frozen | no suppression (rule change only) | budget 5.0 | budget 5.0 + no suppression | rule-sum (pre-registered ablation) | rule-sum + no suppression |
|---|---|---|---|---|---|---|---|---|
| a4-t3-t1_think80_ref-vs-s1_nothink | 73 | budget exhausted | 46;54;60 | 46;54;60 | 73;46;54 HIT | 73;46;54 HIT | 73;46;54 HIT | 73;46;54 HIT |
| a4-t4-r1_thinkretry-vs-s2_nothink16 | 43 | wrong fix | 24;7;44 HIT | 24;73;7 | 24;7;44 HIT | 73;24;7 | 24;7;44 HIT | 24;73;7 |
| a4-t6-s2_nothink16-vs-r1_thinkretry | 38 | incomplete fix | 48;23;39 HIT | 48;23;39 HIT | 48;23;39 HIT | 48;23;39 HIT | 48;23;39 HIT | 48;23;39 HIT |
| a4-t7-w2_deep100-vs-s2_nothink16 | 70 | budget exhausted | 46;12;70 HIT | 46;12;70 HIT | 70;46;12 HIT | 70;46;12 HIT | 46;12;70 HIT | 46;12;70 HIT |
| a4-t9-r2_lb8-vs-w2_deep100 | 60 | incomplete fix | 35;45;29 | 35;45;29 | 35;45;29 | 75;35;45 | 45;35;29 | 45;35;29 |
| a4-t10-w2_deep100-vs-b2_sprint | 15 | wrong localization | 15 HIT | 15 HIT | 15 HIT | 15 HIT | 15 HIT | 15 HIT |
| a4-t11-s1_nothink-vs-b1_fast | 70 | budget exhausted | 26;40 | 70;26;40 HIT | 26;40 | 70;26;40 HIT | 26;40 | 70;26;40 HIT |
| a4-t14-t2_nothink80_d29-vs-b2_sprint | 4 | wrong localization | 21;17;24 | 21;30;17 | 21;17;24 | 30;21;17 | 21;17;24 | 21;30;17 |
| a4-t17-s4_nothink32-vs-s2_nothink16 | 48 | budget exhausted | 22;34;38 | 22;48;34 HIT | 22;34;38 | 48;22;34 HIT | 22;34;38 | 22;48;34 HIT |
| a4-t18-t2_nothink80_d29-vs-s3_nothink24_rep | 1 | budget exhausted | 43;46;18 | 43;46;18 | 43;46;18 | 48;43;18 | 43;46;18 | 43;48;18 |
| a4-t20-s3_nothink24_rep-vs-s1_nothink | 73 | budget exhausted | 23;28;42 | 23;73;28 HIT | 23;28;42 | 73;23;28 HIT | 23;28;42 | 23;73;28 HIT |
| a4-t21-b1_fast-vs-w2_deep100 | 83 | incomplete fix | 56;27;42 | 56;27;42 | 56;27;42 | 56;27;42 | 56;27;42 | 56;27;42 |

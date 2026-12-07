## Stripe task, Claude Sonnet 5.5 (checklist: 33 implementation checks + 31 test checks, 3 judges, majority)

| Way | Run | Checks met (of 64) | Implementation (of 33) | Tests (of 31) | Gates (of 5) | Judges split on | List price | Session minutes | Model calls |
|---|---|---|---|---|---|---|---|---|---|
| plain | 1 | 62 | 32 | 30 | 5 | 2 | $1.40 | 29 | 47 |
| plain | 2 | 61 | 32 | 29 | 5 | 4 | $1.39 | 16 | 38 |
| plain | 3 | 61 | 32 | 29 | 5 | 1 | $1.30 | 15 | 35 |
| chain | 1 | 64 | 33 | 31 | 5 | 0 | $3.63 | 44 | 124 |
| chain | 2 | 63 | 33 | 30 | 5 | 2 | $3.84 | 28 | 125 |
| chain | 3 | 62 | 32 | 30 | 5 | 1 | $3.61 | 29 | 111 |
| persona | 1 | 60 | 32 | 28 | 5 | 2 | $3.15 | 69 | 99 |
| persona | 2 | 57 | 32 | 25 | 5 | 7 | $2.49 | 19 | 61 |
| persona | 3 | 61 | 32 | 29 | 5 | 1 | $3.13 | 23 | 84 |
| openbot-role | 1 | 60 | 32 | 28 | 5 | 2 | $3.89 | 24 | 9 |
| openbot-role | 2 | 60 | 32 | 28 | 5 | 3 | $5.04 | 19 | 11 |
| openbot-role | 3 | 62 | 32 | 30 | 5 | 1 | $4.78 | 17 | 9 |

| Way | Runs | Checks met, each run | Sum | List price, sum | Session minutes, sum |
|---|---|---|---|---|---|
| plain | 3 | 62, 61, 61 | 184 of 192 | $4.09 | 60 |
| chain | 3 | 64, 63, 62 | 189 of 192 | $11.08 | 101 |
| persona | 3 | 60, 57, 61 | 178 of 192 | $8.78 | 111 |
| openbot-role | 3 | 60, 60, 62 | 182 of 192 | $13.71 | 60 |

Checks not met, by run:

- plain r1: P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- plain r2: P0-START-AC1/T3, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- plain r3: P0-START-AC1/T3, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- chain r1: none
- chain r2: P0-START-AC4/T2
- chain r3: P1-WARN-AC1/I1, P1-WARN-AC1/T1
- persona r1: P0-START-AC4/T2, P1-WARN-AC3/T1, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- persona r2: P0-START-AC1/T3, P0-START-AC2/T1, P0-START-AC3/T1, P0-START-AC4/T1, P0-START-AC5/T1, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- persona r3: P0-START-AC1/T3, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- openbot-role r1: P0-START-AC1/T3, P0-START-AC4/T2, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- openbot-role r2: P0-START-AC4/T1, P0-START-AC4/T2, P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2
- openbot-role r3: P1-ENDBEHAVIOR-AC2/I2, P1-ENDBEHAVIOR-AC2/T2

## Claude Haiku 5.5 on M07 and C03 (hidden tests of the real fix)

| Way | Task | Run | Resolved | Hidden tests | Old tests | List price | Session minutes | Model calls |
|---|---|---|---|---|---|---|---|---|
| plain | M07 | 1 | yes | 22/22 | 132/132 | $2.46 | 40 | 157 |
| plain | C03 | 1 | no | 22/22 | 123/124 | $1.30 | 27 | 101 |
| plain | C03 | 2 | yes | 22/22 | 124/124 | $1.57 | 15 | 131 |
| chain | C03 | 1 | no | 21/22 | 124/124 | $6.16 | 94 | 495 |
| chain | C03 | 2 | no | 20/22 | 123/124 | $3.43 | 45 | 343 |
| persona | C03 | 1 | no | 22/22 | 123/124 | $2.53 | 61 | 271 |
| persona | C03 | 2 | yes | 22/22 | 124/124 | $1.99 | 125 | 235 |
| openbot-role | C03 | 1 | no | 21/22 | 123/124 | $2.23 | 27 | 8 |
| openbot-role | C03 | 2 | no | 21/22 | 124/124 | $1.77 | 22 | 8 |

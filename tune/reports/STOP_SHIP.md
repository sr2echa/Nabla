# Stage A Texel v2.1 — STOP_SHIP (dense)

**STOP_SHIP=true. Params::default NOT changed. Hash remains c3deee9880eb64dc.**

## HEADLINE
- tc_mix FALLBACK blitz: RC games=4879, blitz=298501
- source SHA256 `8849b7c81f0a0d8815dd3166b6ee1648818b9670fc90e262da8f1599db389f3c` (13748491880 bytes)
- T-c (fit1) TRIPs; T-sat (fit2) TRIPs; material_ordering_ok=false after ×1000 round
- Hessian @v0.1 froze χ among others: ['omega_chk', 'g_r', 'g_b', 'g_q', 'm_q_eg', 'chi']

## Branch / compute
- branch `tune/texel-v1`
- wall ≈4.75 h × 4 cores ≈ **19.0 CPU-h** (fit start 08:21Z → end 13:06Z)

## Dataset
{
  "counts": {
    "all_quiet_deduped": 1546418,
    "candidates": 2400000,
    "exclusions": 317664,
    "games_test": 9667,
    "games_train": 174009,
    "games_val": 9667,
    "quiet_raw": 1605148,
    "test": 49845,
    "train": 899984,
    "val": 50171
  },
  "wdl": {
    "test": {
      "D": 4585,
      "L": 21610,
      "W": 23650,
      "n": 49845
    },
    "train": {
      "D": 84539,
      "L": 388865,
      "W": 426580,
      "n": 899984
    },
    "val": {
      "D": 4698,
      "L": 21757,
      "W": 23716,
      "n": 50171
    }
  },
  "phi_buckets": {
    "all": {
      "[.25,.5)": 150140,
      "[.5,.75)": 159248,
      "[.75,1]": 558645,
      "[0,.25)": 131967
    },
    "test": {
      "[.25,.5)": 7512,
      "[.5,.75)": 7764,
      "[.75,1]": 28002,
      "[0,.25)": 6567
    },
    "train": {
      "[.25,.5)": 135112,
      "[.5,.75)": 143567,
      "[.75,1]": 502434,
      "[0,.25)": 118871
    },
    "val": {
      "[.25,.5)": 7516,
      "[.5,.75)": 7917,
      "[.75,1]": 28209,
      "[0,.25)": 6529
    }
  },
  "suite": {
    "n": 1000,
    "path": "tune/data/suite_1k.epd",
    "pool": "tune/data/candidates.raw.epd",
    "pool_in_val_games": 77031,
    "requested": 1000,
    "seed": 20261208,
    "source": "suite_pool",
    "stopgap": false
  }
}

## k / ρ / MSE
- k_v01 (train fit) = 0.56354966 → k_after = 0.54266312 (Δk/k≈-3.71%)
- ρ = 0.0001
- MSE train 0.17800916 → 0.17267744
- MSE val   0.17900958 → 0.17353224
- MSE test  0.17781375 → 0.17266155
- χ=0 refit val = 0.17364545; diagnostic val = 0.17356253; rounded val = 0.17353249

## Numerics
- gradient_gate @v0.1: all 21 A knobs pass (rel≤1e-3)
- fsum: rel_err=1.575e-16 pass; thread 1/2/8 bit-identity pass

## Hessian @v0.1
- noise_floor=1.398921e-04 cond 5.892382e+04→6.363691e+02
- frozen: ['omega_chk', 'g_r', 'g_b', 'g_q', 'm_q_eg', 'chi']
- negatives (8): [-0.0377171996902105, -0.00442915322604646, -0.004299218432994734, -0.001631455110937632, -0.0003676987369793247, -0.0002668637716079957, -0.0002537479052974171, -0.00010314636394936726]
- λ ascending: see params.json eigenvalues_v0_1 / report_50

## Hessian @optimum
- λ_opt: [-0.00011016474141190096, -4.347857862488611e-05, 7.993454456699234e-05, 0.00012921559687078372, 0.00018806666579144395, 0.00022295769675650953, 0.00025907179444573347, 0.00040073316272339467, 0.0005591621239780035, 0.0006447937505255738, 0.0008233909626895249, 0.0008328250551434669, 0.0008741065204985031, 0.0009636927479038001, 0.0012340778848503133, 0.0013322582757427945, 0.0013670250495317721, 0.0013836782213183867, 0.0014865348841688766, 0.0015550949748027933, 0.0017892553062023018, 0.0018477305529828964, 0.0024631321909034326, 0.0025745863478512576, 0.0043479762117512675, 0.004423412174022784, 0.006028525346166631, 0.006642399837562942, 0.0106197031191912, 0.011230517467804674, 0.012782040254337828, 0.018932222765690124, 0.03008395383202598, 0.03434920403515257, 0.03918510467498338, 0.050087541875087384, 0.05419977525636817, 0.07232408253085013, 0.09495226951916853, 0.37212588031104993]
- post-opt freeze list (35) triggered refit ≤100 it (val unchanged 0.17356980)

## F1 trigger table
### fit1 tripped=True
- T-a: trip=False Δloss_m=0.00328539 CI[0.00259643,0.00398142] R=1.4457 CI[1.2742,1.5948] flips L1 156→258 p=1; L2 147→280 p=1
- T-b: trip=False Δloss_m=0.0010068 CI[0.000686869,0.00133548] R=0.7530 CI[0.5739,0.9063] flips L1 182→172 p=0.2782; L2 163→181 p=0.8979
- T-c: trip=True report_only=False mode=chi0_refit Δv01=0.000131417 CI[0.000104181,0.000158357] Δm=7.00008e-05 CI[-4.14223e-05,0.000178875] (χ conditional on frozen θ_*)
- T-sat: trip=False terr 0.0301→0.0003 king 0.7641→0.8587
- T-edge near: [{'hi': 6.5, 'lo': 4.0, 'name': 'm_r_mg', 'value': 4.0}, {'hi': 3.0, 'lo': 0.0, 'name': 'h_max_eg', 'value': 3.0}, {'hi': 0.30000001192092896, 'lo': 0.0, 'name': 'psi_b', 'value': 0.0}]
### fit2 tripped=True
- T-a: trip=False Δloss_m=0.00321475 CI[0.00253979,0.00389527] R=1.4146 CI[1.2439,1.5652] flips L1 156→261 p=1; L2 147→280 p=1
- T-b: trip=False Δloss_m=0.000929321 CI[0.000614769,0.00124951] R=0.6951 CI[0.5156,0.8496] flips L1 182→169 p=0.2159; L2 163→175 p=0.8096
- T-c: trip=False report_only=True mode=zeroed_report_only Δv01=0.000131417 CI[0.000104181,0.000158357] Δm=0.000209446 CI[0.000141637,0.000280524] (χ conditional on frozen θ_*)
- T-sat: trip=True terr 0.0301→0.0000 king 0.7641→0.8722
- T-edge near: [{'hi': 6.5, 'lo': 4.0, 'name': 'm_r_mg', 'value': 4.0}, {'hi': 3.0, 'lo': 0.0, 'name': 'h_max_eg', 'value': 3.0}, {'hi': 0.30000001192092896, 'lo': 0.0, 'name': 'psi_b', 'value': 0.0}]

## Material ordering (rounded)
mg: n=2.612 b=3.162 r=4.000 q=9.707 |n-b|=0.550
eg: n=3.013 b=3.103 r=5.115 q=9.400 |n-b|=0.090
FAIL: |m_n_mg−m_b_mg|>0.5

## Per-term std(val)
{
  "after": {
    "conf": 0.19500084146692004,
    "ex": 0.2405618681883433,
    "flux": 0.339292552622041,
    "king": 0.9321955265026358,
    "mat": 2.7118125196900156,
    "pawn": 0.5880544101015006,
    "tempo": 0.011396433149042833,
    "terr": 0.2839851198600381,
    "trop": 0.06697702502026766
  },
  "before": {
    "conf": 0.20116650652276405,
    "ex": 0.2405618681883433,
    "flux": 0.20525934657259295,
    "king": 0.27458432166827046,
    "mat": 2.758400768562777,
    "pawn": 0.7208871384476568,
    "tempo": 0.09969974041115807,
    "terr": 0.16895496748856276,
    "trop": 0.04920245298988119
  }
}

## Old→new (fit1 active/frozen statuses)
- a_s: 2.0 → 2.38078236579895 (candidate)
- alpha_b: 0.800000011920929 → 0.31711024045944214 (tuned)
- alpha_k: 0.5 → 0.8605847358703613 (candidate)
- alpha_n: 0.800000011920929 → 0.5022068023681641 (tuned)
- alpha_p: 1.0 → 0.3091239035129547 (candidate)
- alpha_q: 0.4000000059604645 → 0.2861917316913605 (tuned)
- alpha_r: 0.6000000238418579 → 0.4939509332180023 (candidate)
- b_rho: 0.6000000238418579 → 0.5618541836738586 (candidate)
- beta_1: 1.0 → 1.0 (always_frozen)
- beta_2: 0.6000000238418579 → 0.6000000238418579 (always_frozen)
- chi: 0.3499999940395355 → 0.3499999940395355 (hessian_frozen)
- d_max: 3.0 → 5.731488227844238 (candidate)
- delta_0: 2.5 → 2.5 (always_frozen)
- delta_s: 0.5 → 0.5 (always_frozen)
- delta_tempo: 0.10000000149011612 → 0.011430755257606506 (candidate)
- eps_blk: 0.30000001192092896 → 0.2954219877719879 (candidate)
- eps_k: 0.05000000074505806 → 0.11292994022369385 (candidate)
- g_0: 0.6000000238418579 → 1.4330198764801025 (candidate)
- g_b: 0.019999999552965164 → 0.019999999552965164 (hessian_frozen)
- g_k: 0.30000001192092896 → 0.4079398214817047 (candidate)
- g_n: 0.029999999329447746 → 0.04803778603672981 (candidate)
- g_q: 0.05000000074505806 → 0.05000000074505806 (hessian_frozen)
- g_r: 0.019999999552965164 → 0.019999999552965164 (hessian_frozen)
- gamma_q: 0.5 → 1.1257307529449463 (candidate)
- h_max_eg: 1.5 → 3.0 (tuned)
- h_max_mg: 0.5 → 0.3245767056941986 (candidate)
- lambda: 0.11999999731779099 → 0.050588130950927734 (candidate)
- m_b_eg: 3.4000000953674316 → 3.1027517318725586 (candidate)
- m_b_mg: 3.299999952316284 → 3.161705732345581 (candidate)
- m_n_eg: 3.200000047683716 → 3.012748956680298 (candidate)
- m_n_mg: 3.200000047683716 → 2.611701726913452 (candidate)
- m_q_eg: 9.399999618530273 → 9.399999618530273 (hessian_frozen)
- m_q_mg: 9.0 → 9.707003593444824 (candidate)
- m_r_eg: 5.199999809265137 → 5.1153459548950195 (candidate)
- m_r_mg: 5.0 → 4.0 (candidate)
- mu_b: 0.03500000014901161 → 0.05193173140287399 (candidate)
- mu_n: 0.03999999910593033 → 0.06779016554355621 (candidate)
- mu_q: 0.012000000104308128 → 0.01688416115939617 (candidate)
- mu_r: 0.02500000037252903 → 0.046350594609975815 (candidate)
- nu_sh: 0.5 → 0.5186548829078674 (candidate)
- omega_chk: 0.5 → 0.5 (hessian_frozen)
- psi_b: 0.05000000074505806 → 0.0 (candidate)
- psi_d: 0.15000000596046448 → 0.2312455177307129 (candidate)
- psi_i: 0.15000000596046448 → 0.10300413519144058 (candidate)
- sigma_b: 1.0 → 1.1412394046783447 (candidate)
- theta_bat: 0.8999999761581421 → 0.8999999761581421 (always_frozen)
- theta_en: 0.5 → 0.5 (always_frozen)
- theta_ep: 0.10000000149011612 → 0.10000000149011612 (always_frozen)
- theta_fr: 0.25 → 0.25 (always_frozen)
- theta_pp: 1.0 → 1.0 (always_frozen)
- u_bonus: 5.0 → 1.6750290393829346 (candidate)
- w_0: 0.019999999552965164 → 0.07228130102157593 (candidate)
- w_c: 0.05999999865889549 → 0.06824728846549988 (candidate)
- x_0: 3.0 → 1.736703872680664 (tuned)
- xi: 0.800000011920929 → 0.5041118860244751 (candidate)
- zeta_1: 1.0 → 1.0 (always_frozen)
- zeta_2: 0.30000001192092896 → 0.30000001192092896 (always_frozen)

## Verification (defaults unchanged)
- cargo fmt --all --check: pass
- cargo clippy --release --all-targets -- -D warnings: pass
- cargo test --release: 47 passed
- bench L0/L1/L2: 6a47b1a12c5224eb / df8495f55e672e45 / 8bd5497f52f9efa6 hash c3deee9880eb64dc
- WASM parity: 48/48
- fastchess: not available in env
- Ablate_king_phi default off: benches/hash unchanged

## Not shipped / gaps
- search-coupling + confinement gate counts not instrumented in this tuner run
- Exp7 FENs absent from committed results (not excluded); Exp6 candidates excluded

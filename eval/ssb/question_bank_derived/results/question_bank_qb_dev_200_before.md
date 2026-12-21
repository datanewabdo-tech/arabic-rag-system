# Question-bank evaluation - qb_dev_200_before

Dataset: `development_questions.jsonl` (sealed: False). Role: chat_user.

| Metric | Value |
|---|---|
| n | 200 |
| verified_n | 200 |
| verified_accuracy | 0.59 |
| arabic_accuracy | 0.55 |
| english_accuracy | 0.63 |
| citation_precision | 0.0 |
| language_match_rate | 0.965 |
| unsupported_claim_rate | 0.001 |
| contamination_count | 14 |
| parity_rate | 0.64 |
| p50_s | 0.73 |
| p95_s | 29.24 |

By category:

| Category | N | Passed | Rate |
|---|---|---|---|
| ais_vessel_metrics | 200 | 118 | 0.59 |

Root causes of failures (heuristic):

- citation_marker_or_source: 45
- abstained_on_answerable: 17
- answer_value: 10
- other: 10

## Failed cases

| ID | Lang | Question | Failed checks | Answer (short) | Root cause |
|---|---|---|---|---|---|
| SSBQA-00017 | en | SSBQA-00017 | mmsi=232041694, hours=0, answered, citation_supports_expected_source | The longest interval between consecutive AIS fixes for VIRTUOUS STRIKER is not mentioned in the provided sources [1].  N | citation_marker_or_source |
| SSBQA-00019 | ar | SSBQA-00019 | vessel~VIRTUOUS STRIKER, mmsi=232041694, hours=0, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00020 | ar | SSBQA-00020 | vessel~VIRTUOUS STRIKER, mmsi=232041694, hours=0, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00022 | en | SSBQA-00022 | mmsi=232041694, count=0, answered, citation_supports_expected_source | The AIS reporting interval for VIRTUOUS STRIKER is 6 hours to 7 days [1][2]. However, the specific count of AIS reportin | citation_marker_or_source |
| SSBQA-00049 | en | SSBQA-00049 | count=4 | Identity mmsi:256160000: MMSI 256160000, IMO 9743758; names: chemical challenger.   - fixes: 12 records   - tracked-vess | answer_value |
| SSBQA-00050 | en | SSBQA-00050 | mmsi=256160000, count=4, citation_supports_expected_source | The CHEMICAL CHALLENGER was observed on 2026-12-08 and 2026-12-09. [6][3]  Note: the source page may be unreliable (corr | citation_marker_or_source |
| SSBQA-00051 | ar | SSBQA-00051 | vessel~CHEMICAL CHALLENGER, mmsi=256160000, count=4 | في كم يومًا مختلفًا بالتوقيت العالمي توجد تثبيتات AIS للسفينة CHEMICAL  تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن الن | answer_value |
| SSBQA-00052 | ar | SSBQA-00052 | mmsi=256160000, count=4, citation_supports_expected_source | على مدار 2 تاريخًا مختلفًا ظهرت بيانات AIS للسفينة CHEMICAL CHALLENGER [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت اله | citation_marker_or_source |
| SSBQA-00058 | en | SSBQA-00058 | answered, no_other_vessel_mmsi | There are multiple mentions of the AIS reporting interval for the CHEMICAL CHALLENGER. According to the sources: Therefo | other |
| SSBQA-00061 | en | SSBQA-00061 | vessel~CHEMICAL CHALLENGER, citation_supports_expected_source, no_other_vessel_mmsi | 18 vessels have at least one AIS gap longer than 24 h. [1]  mmsi \| gaps \| longest h \| first gap start \| first gap en | citation_marker_or_source |
| SSBQA-00062 | en | SSBQA-00062 | mmsi=256160000, count=3, threshold_hours=24, answered | The interval between consecutive fixes for CHEMICAL CHALLENGER did not exceed one day according to the provided sources. | answer_value |
| SSBQA-00063 | ar | SSBQA-00063 | threshold_hours=24 | السفينة: CHEMICAL CHALLENGER (مفتاح mmsi:256160000، MMSI 256160000، IMO 9743758) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط A | other |
| SSBQA-00064 | ar | SSBQA-00064 | vessel~CHEMICAL CHALLENGER, mmsi=256160000, count=3, threshold_hours=24, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00072 | ar | SSBQA-00072 | value=12.1, citation_supports_expected_source, no_other_vessel_mmsi | أكبر قيمة SOG مسجلة للسفينة CHEMICAL CHALLENGER هي 0 [1].  تعذّرت قراءة الجدول في الصفحة input بشكل موثوق، لذلك لم تُحسب | citation_marker_or_source |
| SSBQA-00108 | ar | SSBQA-00108 | citation_supports_expected_source, no_other_vessel_mmsi | أكبر قيمة SOG مسجلة للسفينة ASCALON هي 11.6 [1].  تعذّرت قراءة الجدول في الصفحة input بشكل موثوق، لذلك لم تُحسب منه أي ق | citation_marker_or_source |
| SSBQA-00114 | en | SSBQA-00114 | mmsi=303657000, answered, citation_supports_expected_source | The earliest timestamp in the AIS fixes for MAERSK KENSINGTON is 2026-12-07T04:39:00.000Z [1].  The table on page 2 coul | citation_marker_or_source |
| SSBQA-00116 | ar | SSBQA-00116 | citation_supports_expected_source, no_other_vessel_mmsi | أقدم توقيت متاح لبيانات AIS الخاصة بالسفينة MAERSK KENSINGTON هو 2026-12-07T04:39:00.000Z [1].  تعذّرت قراءة الجدول في ا | citation_marker_or_source |
| SSBQA-00173 | en | SSBQA-00173 | value=17.233 | Vessel: GASLOG WELLINGTON (vessel key mmsi:310817000, MMSI 310817000, IMO 9876660) Period: all available fixes; AIS fixe | other |
| SSBQA-00174 | en | SSBQA-00174 | value=17.233 | Vessel: GASLOG WELLINGTON (vessel key mmsi:310817000, MMSI 310817000, IMO 9876660) Period: all available fixes; AIS fixe | other |
| SSBQA-00175 | ar | SSBQA-00175 | value=17.233 | السفينة: GASLOG WELLINGTON (مفتاح mmsi:310817000، MMSI 310817000، IMO 9876660) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS | other |
| SSBQA-00176 | ar | SSBQA-00176 | value=17.233 | السفينة: GASLOG WELLINGTON (مفتاح mmsi:310817000، MMSI 310817000، IMO 9876660) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS | other |
| SSBQA-00197 | en | SSBQA-00197 | vessel~SEAPEAK CREOLE, mmsi=311000246, hours=49.429, start_utc=2026-12-13T04:09:52Z, end_utc=2026-12-15T05:35:35Z, answered | This information was not found in the available documents. | abstained_on_answerable |
| SSBQA-00198 | en | SSBQA-00198 | hours=49.429 | Vessel: SEAPEAK CREOLE (vessel key mmsi:311000246, MMSI 311000246, IMO 9681687) Period: all available fixes; AIS fixes:  | answer_value |
| SSBQA-00199 | ar | SSBQA-00199 | vessel~SEAPEAK CREOLE, mmsi=311000246, hours=49.429, start_utc=2026-12-13T04:09:52Z, end_utc=2026-12-15T05:35:35Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00200 | ar | SSBQA-00200 | vessel~SEAPEAK CREOLE, mmsi=311000246, hours=49.429, start_utc=2026-12-13T04:09:52Z, end_utc=2026-12-15T05:35:35Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00205 | en | SSBQA-00205 | vessel~SEAPEAK CREOLE, citation_supports_expected_source, no_other_vessel_mmsi | 18 vessels have at least one AIS gap longer than 24 h. [1]  mmsi \| gaps \| longest h \| first gap start \| first gap en | citation_marker_or_source |
| SSBQA-00206 | en | SSBQA-00206 | vessel~SEAPEAK CREOLE, mmsi=311000246, count=2, threshold_hours=24, answered | This information was not found in the available documents. | abstained_on_answerable |
| SSBQA-00207 | ar | SSBQA-00207 | count=2, threshold_hours=24 | السفينة: SEAPEAK CREOLE (مفتاح mmsi:311000246، MMSI 311000246، IMO 9681687) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS: 1 | answer_value |
| SSBQA-00208 | ar | SSBQA-00208 | vessel~SEAPEAK CREOLE, mmsi=311000246, count=2, threshold_hours=24, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00222 | en | SSBQA-00222 | mmsi=338219000, citation_supports_expected_source | The earliest timestamp in the AIS fixes for LIBERTY GRACE is 2026-12-12T12:03:30.000Z [1].  Note: the source page may be | citation_marker_or_source |
| SSBQA-00224 | ar | SSBQA-00224 | mmsi=338219000, citation_supports_expected_source | أقدم توقيت متاح لبيانات AIS الخاصة بالسفينة LIBERTY GRACE هو 2026-12-12T12:03:30.000Z [4].  تنبيه: قد تكون الصفحة المصدر | citation_marker_or_source |
| SSBQA-00233 | en | SSBQA-00233 | mmsi=338219000, hours=58.43, start_utc=2026-12-10T01:28:01Z, end_utc=2026-12-12T11:53:50Z, answered, citation_supports_expected_source | The longest interval between consecutive AIS fixes for LIBERTY GRACE is 43 hours [1].  Note: some numbers in the answer  | citation_marker_or_source |
| SSBQA-00235 | ar | SSBQA-00235 | mmsi=338219000, hours=58.43, start_utc=2026-12-10T01:28:01Z, end_utc=2026-12-12T11:53:50Z, citation_supports_expected_source | أطول فترة بين تثبيتين متتاليين للسفينة LIBERTY GRACE هي 43 ساعة. هذا تم تسجيله في التقرير الذي أظهر أن السفينة لم ترسل م | citation_marker_or_source |
| SSBQA-00236 | ar | SSBQA-00236 | mmsi=338219000, hours=58.43, start_utc=2026-12-10T01:28:01Z, end_utc=2026-12-12T11:53:50Z, citation_supports_expected_source | أكبر فجوة في إرسال AIS للسفينة LIBERTY GRACE وفقًا لحسابات ملف التثبيتات هي 43 ساعة [1].  تنبيه: بعض الأرقام في الإجابة  | citation_marker_or_source |
| SSBQA-00238 | en | SSBQA-00238 | mmsi=338219000, answered, citation_supports_expected_source | The AIS reporting interval for LIBERTY GRACE is 6 hours to 7 days, as specified in the settings [1].  For the specific c | citation_marker_or_source |
| SSBQA-00269 | en | SSBQA-00269 | mmsi=338619000, hours=61.187, end_utc=2026-12-10T20:42:10Z, answered, citation_supports_expected_source | The longest interval between consecutive AIS fixes for ALLIANCE NORFOLK is 46 hours [1].  Note: some numbers in the answ | citation_marker_or_source |
| SSBQA-00271 | ar | SSBQA-00271 | vessel~ALLIANCE NORFOLK, mmsi=338619000, hours=61.187, start_utc=2026-12-08T07:30:58Z, end_utc=2026-12-10T20:42:10Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00272 | ar | SSBQA-00272 | mmsi=338619000, hours=61.187, end_utc=2026-12-10T20:42:10Z, citation_supports_expected_source | أكبر فجوة في إرسال AIS للسفينة ALLIANCE NORFOLK وفقًا لحسابات ملف التثبيتات هي 46 ساعة [2].  تنبيه: بعض الأرقام في الإجا | citation_marker_or_source |
| SSBQA-00294 | en | SSBQA-00294 | mmsi=366102000, timestamp_utc=2026-12-06T12:59:45Z, citation_supports_expected_source | The earliest timestamp in the AIS fixes for LIBERTY PROMISE is 2026-12-08T09:08 . [6]  Note: the source page may be unre | citation_marker_or_source |
| SSBQA-00296 | ar | SSBQA-00296 | mmsi=366102000, timestamp_utc=2026-12-06T12:59:45Z, citation_supports_expected_source | أقدم توقيت متاح لبيانات AIS الخاصة بالسفينة LIBERTY PROMISE هو 2026-12-08T06:50:34.000Z [2].  تنبيه: بعض الأرقام في الإج | citation_marker_or_source |
| SSBQA-00301 | en | SSBQA-00301 | count=9 | Identity mmsi:366102000: MMSI 366102000, IMO 9448425; names: liberty promise.   - fixes: 275 records   - tracked-vessels | answer_value |
| SSBQA-00302 | en | SSBQA-00302 | mmsi=366102000, answered, citation_supports_expected_source | The vessel LIBERTY PROMISE was observed on 2026-12-08 and 2026-12-09. Therefore, it was observed across 2 different days | citation_marker_or_source |
| SSBQA-00303 | ar | SSBQA-00303 | mmsi=366102000, citation_supports_expected_source | توجد تثبيتات AIS للسفينة LIBERTY PROMISE في يومين مختلفين بالتوقيت العالمي، وهما 2026-12-08 و2026-12-09. [5]  تنبيه: قد  | citation_marker_or_source |
| SSBQA-00304 | ar | SSBQA-00304 | mmsi=366102000, count=9, citation_supports_expected_source | ظهرت بيانات AIS للسفينة LIBERTY PROMISE على مدار 1 تاريخ مختلف [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية: LIB | citation_marker_or_source |
| SSBQA-00305 | en | SSBQA-00305 | mmsi=366102000, hours=50.262, start_utc=2026-12-06T12:59:45Z, answered, citation_supports_expected_source, no_other_vessel_mmsi | The longest interval between consecutive AIS fixes for LIBERTY PROMISE is 490 hours . [1]  The table on page 2 could not | citation_marker_or_source |
| SSBQA-00307 | ar | SSBQA-00307 | vessel~LIBERTY PROMISE, mmsi=366102000, hours=50.262, start_utc=2026-12-06T12:59:45Z, end_utc=2026-12-08T15:15:27Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00308 | ar | SSBQA-00308 | vessel~LIBERTY PROMISE, mmsi=366102000, hours=50.262, start_utc=2026-12-06T12:59:45Z, end_utc=2026-12-08T15:15:27Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00313 | en | SSBQA-00313 | vessel~LIBERTY PROMISE, citation_supports_expected_source, no_other_vessel_mmsi | 18 vessels have at least one AIS gap longer than 24 h. [1]  mmsi \| gaps \| longest h \| first gap start \| first gap en | citation_marker_or_source |
| SSBQA-00314 | en | SSBQA-00314 | vessel~LIBERTY PROMISE, mmsi=366102000, count=2, threshold_hours=24, answered | This information was not found in the available documents. | abstained_on_answerable |
| SSBQA-00315 | ar | SSBQA-00315 | count=2, threshold_hours=24 | السفينة: LIBERTY PROMISE (مفتاح mmsi:366102000، MMSI 366102000، IMO 9448425) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS:  | answer_value |
| SSBQA-00316 | ar | SSBQA-00316 | vessel~LIBERTY PROMISE, mmsi=366102000, count=2, threshold_hours=24, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00330 | en | SSBQA-00330 | answered, citation_supports_expected_source, no_other_vessel_mmsi | The earliest timestamp in the AIS fixes for LIBERTY POWER is 2026-12-08T09:17 . [2][5]  The table on page 2 could not be | citation_marker_or_source |
| SSBQA-00332 | ar | SSBQA-00332 | mmsi=366599000, citation_supports_expected_source | أقدم توقيت متاح لبيانات AIS الخاصة بالسفينة LIBERTY POWER هو 2026-12-08 09:17 [6].  تنبيه: بعض الأرقام في الإجابة أعلاه  | citation_marker_or_source |
| SSBQA-00346 | en | SSBQA-00346 | mmsi=366599000, threshold_hours=6, answered, citation_supports_expected_source | There are two mentions of LIBERTY POWER in the sources:  1. In [1], it is mentioned that LIBERTY POWER has a destination | citation_marker_or_source |
| SSBQA-00360 | ar | SSBQA-00360 | citation_supports_expected_source, no_other_vessel_mmsi | أكبر قيمة SOG مسجلة للسفينة LIBERTY POWER هي 0 [1].  تعذّرت قراءة الجدول في الصفحة input بشكل موثوق، لذلك لم تُحسب منه أ | citation_marker_or_source |
| SSBQA-00377 | en | SSBQA-00377 | hours=296.199, start_utc=2026-11-26T22:23:45Z, answered, citation_supports_expected_source, no_other_vessel_mmsi | The longest interval between consecutive AIS fixes for NAVIOS FELIX is 225 hours [5].  The table on page input could not | citation_marker_or_source |
| SSBQA-00379 | ar | SSBQA-00379 | vessel~NAVIOS FELIX, mmsi=374804000, hours=296.199, start_utc=2026-11-26T22:23:45Z, end_utc=2026-12-09T06:35:40Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00380 | ar | SSBQA-00380 | vessel~NAVIOS FELIX, mmsi=374804000, hours=296.199, start_utc=2026-11-26T22:23:45Z, end_utc=2026-12-09T06:35:40Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00402 | en | SSBQA-00402 | mmsi=477249500, answered, citation_supports_expected_source | The earliest timestamp in the AIS fixes for MAERSK CHICAGO is 2026-12-05T14:29:48.000Z [3].  The table on page 2 could n | citation_marker_or_source |
| SSBQA-00404 | ar | SSBQA-00404 | mmsi=477249500, citation_supports_expected_source | أقدم توقيت متاح لبيانات AIS الخاصة بالسفينة MAERSK CHICAGO هو 2026-12-05T14:29:48.000Z [6].  تعذّرت قراءة الجدول في الصف | citation_marker_or_source |
| SSBQA-00410 | en | SSBQA-00410 | mmsi=477249500, citation_supports_expected_source | MAERSK CHICAGO was observed on 2026-12-08 and 2026-12-09. [5][6]  Note: the source page may be unreliable (corrupted ext | citation_marker_or_source |
| SSBQA-00411 | ar | SSBQA-00411 | mmsi=477249500, citation_supports_expected_source | في كم يومًا مختلفًا بالتوقيت العالمي توجد تثبيتات AIS للسفينة MAERSK الإجابة: توجد تثبيتات AIS للسفينة MAERSK CHICAGO في | citation_marker_or_source |
| SSBQA-00412 | ar | SSBQA-00412 | mmsi=477249500, count=2, citation_supports_expected_source | على مدار 3 تاريخًا مختلفًا ظهرت بيانات AIS للسفينة MAERSK CHICAGO [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية:  | citation_marker_or_source |
| SSBQA-00432 | ar | SSBQA-00432 | value=19.8, citation_supports_expected_source, no_other_vessel_mmsi | أكبر قيمة SOG مسجلة للسفينة MAERSK CHICAGO هي 15.4 [1].  تعذّرت قراءة الجدول في الصفحة input بشكل موثوق، لذلك لم تُحسب م | citation_marker_or_source |
| SSBQA-00454 | en | SSBQA-00454 | vessel~MAERSK KARACHI, mmsi=477728400, count=7, threshold_hours=6, answered | This information was not found in the available documents. | abstained_on_answerable |
| SSBQA-00461 | en | SSBQA-00461 | value=8.153 | Vessel: MAERSK KARACHI (vessel key mmsi:477728400, MMSI 477728400, IMO 9162215) Period: all available fixes; AIS fixes:  | other |
| SSBQA-00462 | en | SSBQA-00462 | value=8.153 | Vessel: MAERSK KARACHI (vessel key mmsi:477728400, MMSI 477728400, IMO 9162215) Period: all available fixes; AIS fixes:  | other |
| SSBQA-00463 | ar | SSBQA-00463 | value=8.153 | السفينة: MAERSK KARACHI (مفتاح mmsi:477728400، MMSI 477728400، IMO 9162215) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS: 4 | other |
| SSBQA-00464 | ar | SSBQA-00464 | value=8.153 | السفينة: MAERSK KARACHI (مفتاح mmsi:477728400، MMSI 477728400، IMO 9162215) الفترة: كل نقاط AIS المتاحة؛ عدد نقاط AIS: 4 | other |
| SSBQA-00468 | ar | SSBQA-00468 | mmsi=477728400, value=12.6, citation_supports_expected_source | أكبر قيمة SOG مسجلة للسفينة MAERSK KARACHI هي 26 kn [5].  تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن النظام من ربطها ب | citation_marker_or_source |
| SSBQA-00481 | en | SSBQA-00481 | count=7 | Identity mmsi:538008129: MMSI 538008129, IMO 9718222; names: genco liberty.   - fixes: 12 records   - tracked-vessels: 1 | answer_value |
| SSBQA-00482 | en | SSBQA-00482 | mmsi=538008129, count=7, citation_supports_expected_source | GENCO LIBERTY was observed on 2026-12-08 and 2026-12-09. [1][2][3][6]  Note: the source page may be unreliable (corrupte | citation_marker_or_source |
| SSBQA-00483 | ar | SSBQA-00483 | vessel~GENCO LIBERTY, mmsi=538008129, count=7 | في كم يومًا مختلفًا بالتوقيت العالمي توجد تثبيتات AIS للسفينة GENCO  تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن النظام | answer_value |
| SSBQA-00484 | ar | SSBQA-00484 | mmsi=538008129, count=7, citation_supports_expected_source | ظهرت بيانات AIS للسفينة GENCO LIBERTY على مدار 1 تاريخ مختلف [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية: GENCO | citation_marker_or_source |
| SSBQA-00485 | en | SSBQA-00485 | hours=32.4, answered, citation_supports_expected_source, no_other_vessel_mmsi | The longest interval between consecutive AIS fixes for GENCO LIBERTY is 21 hours [1].  The table on page 2 could not be  | citation_marker_or_source |
| SSBQA-00487 | ar | SSBQA-00487 | vessel~GENCO LIBERTY, mmsi=538008129, hours=32.4, start_utc=2026-12-09T09:28:29Z, end_utc=2026-12-10T17:52:29Z, answered | لم يتم العثور على هذه المعلومة في المستندات المتاحة. | abstained_on_answerable |
| SSBQA-00488 | ar | SSBQA-00488 | mmsi=538008129, hours=32.4, citation_supports_expected_source | أكبر فجوة في إرسال AIS للسفينة GENCO LIBERTY وفقًا لحسابات ملف التثبيتات هو 21 ساعة [2].  تعذّرت قراءة الجدول في الصفحة  | citation_marker_or_source |
| SSBQA-00504 | ar | SSBQA-00504 | value=13.1, citation_supports_expected_source, no_other_vessel_mmsi | أكبر قيمة SOG مسجلة للسفينة GENCO LIBERTY هي 10.4 [1].  تعذّرت قراءة الجدول في الصفحة input بشكل موثوق، لذلك لم تُحسب من | citation_marker_or_source |
| SSBQA-00517 | en | SSBQA-00517 | count=3 | Identity mmsi:563291900: MMSI 563291900, IMO 9967976; names: zim emerald.   - fixes: 53 records   - tracked-vessels: 1 r | answer_value |
| SSBQA-00518 | en | SSBQA-00518 | mmsi=563291900, count=3, answered, citation_supports_expected_source | The ZIM EMERALD was observed on 2026-12-08 and 2026-12-09. Therefore, it was observed across 2 different days [1][2][4][ | citation_marker_or_source |
| SSBQA-00519 | ar | SSBQA-00519 | mmsi=563291900, citation_supports_expected_source | في 3 أيام مختلفة بالتوقيت العالمي توجد تثبيتات AIS للسفينة ZIM EMERALD [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت اله | citation_marker_or_source |
| SSBQA-00520 | ar | SSBQA-00520 | mmsi=563291900, citation_supports_expected_source | على مدار 3 تاريخًا مختلفًا ظهرت بيانات AIS للسفينة ZIM EMERALD [1].  مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية: ZIM | citation_marker_or_source |

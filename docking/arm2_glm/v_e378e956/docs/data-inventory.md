# PostGIS data inventory — nuraghe ABM (the project's PostGIS database, read-only role)

Profiled 2026-11-04. PostgreSQL 15.17 / PostGIS. All SQL run verbatim via `psql` with the read-only role.
Schemas: `nurnet` (GeoPortal data), plus internal source and backup schemas.

**Data model discovered (important):** `nurnet.sito` mixes two levels:
- `livello = 1` (13,056 rows): real site records, all with `tipologia` set.
- `livello = 2` (3,655 rows): *grouping / "insieme"* records — 3,612 with empty `tipologia` + 43 settlement rows (Villaggio nuragico 28, Capanna 9, Insediamento sparso 6). These are the only rows with `member_count` populated, and they are exactly the `insieme_codice_nur` values of `nurnet.membership` (1,916 of the 3,655 are referenced).
- `carattere` and `grouping_type` are empty for ALL `tipologia LIKE 'Nuraghe%'` rows (7,488 rows).

---

## 1. SITE UNIVERSE

```sql
SELECT tipologia, count(*) AS total,
  count(geom) AS with_geom,
  count(altitudine) AS with_alt,
  count(nullif(trim(descr_it),'')) AS with_descr,
  count(nullif(trim(materiale),'')) AS with_mat
FROM nurnet.sito
WHERE tipologia IN ('Nuraghe monotorre','Nuraghe','Nuraghe polilobato','Nuraghe complesso','Nuraghe non classificato')
GROUP BY tipologia ORDER BY total DESC;
```

| tipologia | total | geom | altitudine | descr_it | materiale |
|---|---|---|---|---|---|
| Nuraghe monotorre | 2991 | 2991 | 2913 (97.4%) | 2349 (78.5%) | 2343 (78.3%) |
| Nuraghe | 2628 | 2628 | 1742 (66.3%) | 1143 (43.5%) | 1296 (49.3%) |
| Nuraghe polilobato | 669 | 669 | 657 (98.2%) | 619 (92.5%) | 615 (91.9%) |
| Nuraghe complesso | 646 | 646 | 610 (94.4%) | 549 (85.0%) | 565 (87.5%) |
| Nuraghe non classificato | 375 | 375 | 335 (89.3%) | 2 (0.5%) | 0 (0.0%) |

All 5 (incl. non classificato):

```sql
SELECT count(*) total, count(geom) w_geom, count(altitudine) w_alt,
 count(nullif(trim(descr_it),'')) w_descr, count(nullif(trim(materiale),'')) w_mat,
 round(100.0*count(altitudine)/count(*),1) pct_alt,
 round(100.0*count(nullif(trim(descr_it),''))/count(*),1) pct_descr,
 round(100.0*count(nullif(trim(materiale),''))/count(*),1) pct_mat
FROM nurnet.sito
WHERE tipologia IN ('Nuraghe monotorre','Nuraghe','Nuraghe polilobato','Nuraghe complesso','Nuraghe non classificato');
```

total=7309 | geom=7309 (100%) | alt=6257 (85.6%) | descr=4662 (63.8%) | materiale=4819 (65.9%)

Excluding 'Nuraghe non classificato' (the 4 analytic typologies):

```sql
SELECT count(*) total, count(geom) w_geom, count(altitudine) w_alt,
 count(nullif(trim(descr_it),'')) w_descr, count(nullif(trim(materiale),'')) w_mat,
 round(100.0*count(geom)/count(*),1) pct_geom, round(100.0*count(altitudine)/count(*),1) pct_alt,
 round(100.0*count(nullif(trim(descr_it),''))/count(*),1) pct_descr,
 round(100.0*count(nullif(trim(materiale),''))/count(*),1) pct_mat
FROM nurnet.sito WHERE tipologia IN ('Nuraghe monotorre','Nuraghe','Nuraghe polilobato','Nuraghe complesso');
```

total=6934 | geom=6934 (100.0%) | alt=5922 (85.4%) | descr=4660 (67.2%) | materiale=4819 (69.5%)

Altitudine summary for the 5: mean 328.3 m, min 1, max 1326 (mean over 6257 non-null).

---

## 2. TOWER COUNTS

Keyword counts:

```sql
SELECT tipologia, count(*) AS n,
 count(*) FILTER (WHERE descr_it ~* 'torri') AS has_torri,
 count(*) FILTER (WHERE descr_it ~* 'torre') AS has_torre,
 count(*) FILTER (WHERE descr_it ~* '\m[0-9]+\M') AS has_digit,
 count(*) FILTER (WHERE descr_it ~* '\m(due|tre|quattro|cinque|sei|sette|otto|nove|dieci)\M') AS has_spelled,
 count(*) FILTER (WHERE descr_it ~* '(tetralobato|trilobato|bilobato|esalobato|quadrilobato)') AS has_lobato
FROM nurnet.sito
WHERE tipologia IN ('Nuraghe polilobato','Nuraghe complesso','Nuraghe','Nuraghe monotorre')
GROUP BY 1 ORDER BY 3 DESC;
```

| tipologia | n | torri | torre | digit | spelled | lobato |
|---|---|---|---|---|---|---|
| Nuraghe polilobato | 669 | 428 | 325 | 107 | 459 | 99 |
| Nuraghe complesso | 646 | 38 | 142 | 71 | 65 | 15 |
| Nuraghe | 2628 | 14 | 81 | 275 | 58 | 3 |
| Nuraghe monotorre | 2991 | 13 | 1783 | 257 | 396 | 4 |

### Candidate extraction v1 (first "N torri/torre" match, else -lobato suffix)

```sql
WITH t AS (
  SELECT tipologia, descr_it,
    (SELECT (CASE lower(m[1]) WHEN 'una' THEN 1 WHEN 'due' THEN 2 WHEN 'tre' THEN 3 WHEN 'quattro' THEN 4
       WHEN 'cinque' THEN 5 WHEN 'sei' THEN 6 WHEN 'sette' THEN 7 WHEN 'otto' THEN 8
       WHEN 'nove' THEN 9 WHEN 'dieci' THEN 10 ELSE (m[1])::int END)
     FROM regexp_matches(descr_it, '\m(una|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|[0-9]+)\s+torr(i|e)', 'i') AS m
     LIMIT 1) AS n_torri,
    (SELECT (CASE WHEN m[1] ~* 'mono' THEN 1 WHEN m[1] ~* '(bi|dil)' THEN 2
       WHEN m[1] ~* 'tri' THEN 3 WHEN m[1] ~* '(tetra|quadru|quadri)' THEN 4
       WHEN m[1] ~* 'penta' THEN 5 WHEN m[1] ~* 'esa' THEN 6 END)
     FROM regexp_matches(descr_it, '\m(monolobato|dilobato|bilobato|trilobato|tetralobato|quadrilobato|pentalobato|esalobato)\M', 'i') AS m
     LIMIT 1) AS n_lobato
  FROM nurnet.sito
  WHERE tipologia IN ('Nuraghe polilobato','Nuraghe complesso','Nuraghe','Nuraghe monotorre')
)
SELECT tipologia, count(*) n,
 count(n_torri) n_num_torri, count(n_lobato) n_lobato,
 count(*) FILTER (WHERE n_torri IS NOT NULL OR n_lobato IS NOT NULL) n_extractable,
 round(100.0*count(*) FILTER (WHERE n_torri IS NOT NULL OR n_lobato IS NOT NULL)/count(*),1) pct_extractable
FROM t GROUP BY 1 ORDER BY 2 DESC;
```

| tipologia | n | from "N torri" | from -lobato | extractable | % |
|---|---|---|---|---|---|
| Nuraghe polilobato | 669 | 484 | 99 | 513 | **76.7%** |
| Nuraghe complesso | 646 | 53 | 18 | 70 | **10.8%** |
| Nuraghe monotorre | 2991 | 60 | 4 | 63 | 2.1% |
| Nuraghe | 2628 | 24 | 3 | 26 | 1.0% |

Extracted-value distribution (polilobato + complesso, v1): polilobato 1:188, 2:172, 3:89, 4:59, 5:4, 9:1; complesso 1:28, 2:14, 3:12, 4:10, 5:5, 7:1. Note the v1 "1" bucket is inflated by the "una torre centrale e ... N torri aggiunte" idiom where the FIRST regex match grabs the central tower, not the total.

10 sample extractions (v1):

```sql
SELECT codice_nur, nome, tipologia,
 COALESCE(
  (SELECT (CASE lower(m[1]) WHEN 'una' THEN 1 WHEN 'due' THEN 2 WHEN 'tre' THEN 3 WHEN 'quattro' THEN 4
    WHEN 'cinque' THEN 5 WHEN 'sei' THEN 6 ELSE (m[1])::int END)
   FROM regexp_matches(descr_it, '\m(una|due|tre|quattro|cinque|sei|[0-9]+)\s+torr(i|e)', 'i') AS m LIMIT 1)::text,
  (SELECT CASE WHEN m[1] ~* '(bi|dil)' THEN '2(lobato)' WHEN m[1] ~* 'tri' THEN '3(lobato)'
    WHEN m[1] ~* '(tetra|quadru|quadri)' THEN '4(lobato)' WHEN m[1] ~* 'esa' THEN '6(lobato)' END
   FROM regexp_matches(descr_it, '\m(monolobato|dilobato|bilobato|trilobato|tetralobato|quadrilobato|pentalobato|esalobato)\M', 'i') AS m LIMIT 1)) AS extracted,
 left(regexp_replace(descr_it,'\s+',' ','g'),90) AS descr_head
FROM nurnet.sito
WHERE tipologia IN ('Nuraghe polilobato','Nuraghe complesso')
 AND (descr_it ~* '\m(una|due|tre|quattro|cinque|[0-9]+)\s+torr(i|e)' OR descr_it ~* '(bilobato|trilobato|tetralobato|quadrilobato|esalobato)')
LIMIT 10;
```

| codice | nome | extracted | descr head |
|---|---|---|---|
| NUR00052800 | Nuraghe Leporada | 4(lobato) | "Il nuraghe complesso quadrilobato, è ridotto ad un mucchio…" |
| NUR00053700 | Nuraghe Serra 'e Cresia | 1 | "complesso tipo a tancato con un mastio e una torre aggiunta…" |
| NUR00057500 | Nuraghe Sianeddu | 2 | "complesso con mastio e due torri laterali…" |
| NUR00057600 | Nuraghe Caombus | 1 | "…una torre centrale e un cortile con tre torri laterali" |
| NUR00057900 | Nuraghe Marghini Grutzu | 2 | "complesso con mastio e due torri laterali…" |
| NUR00059000 | Nuraghe Muras | 1 | "a tancato con una torre principale e una torre secondaria" |
| NUR00059300 | Nuraghe Civas | 1 | "con addizione frontale di una torre secondaria…" |
| NUR00060000 | Nuraghe Zafferano | 2 | "tipo a tancato, con due torri e un cortile in mezzo" |
| NUR00065900 | Nuraghe Serbissi | 1 | "una torre centrale e bastioni con tre torri aggiunte" |
| NUR00067401 | Nuraghe Carroccia | 1 | "una torre centrale e bastioni con almeno tre torri aggiunte" |

### Candidate extraction v2 (max over all matches, falling back to -lobato, then `lineage->>'towers'`)

```sql
WITH t AS (
  SELECT tipologia, descr_it, lineage,
    COALESCE(
      (SELECT max(CASE lower(m[1]) WHEN 'una' THEN 1 WHEN 'due' THEN 2 WHEN 'tre' THEN 3 WHEN 'quattro' THEN 4
        WHEN 'cinque' THEN 5 WHEN 'sei' THEN 6 WHEN 'sette' THEN 7 WHEN 'otto' THEN 8 WHEN 'nove' THEN 9
        WHEN 'dieci' THEN 10 ELSE (m[1])::int END)
       FROM regexp_matches(descr_it, '\m(una|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|[0-9]+)\s+torr(i|e)', 'i') m),
      (SELECT CASE WHEN m[1] ~* '(bi|dil)' THEN 2 WHEN m[1] ~* 'tri' THEN 3
        WHEN m[1] ~* '(tetra|quadru|quadri)' THEN 4 WHEN m[1] ~* 'penta' THEN 5 WHEN m[1] ~* 'esa' THEN 6 END
       FROM regexp_matches(descr_it, '\m(monolobato|dilobato|bilobato|trilobato|tetralobato|quadrilobato|pentalobato|esalobato)\M', 'i') m),
      (lineage->>'towers')::int
    ) AS n_towers
  FROM nurnet.sito
  WHERE tipologia IN ('Nuraghe polilobato','Nuraghe complesso','Nuraghe','Nuraghe monotorre')
)
SELECT tipologia, count(*) n, count(n_towers) AS n_extractable,
 round(100.0*count(n_towers)/count(*),1) AS pct_extractable
FROM t GROUP BY 1 ORDER BY 2 DESC;
```

| tipologia | n | extractable | % |
|---|---|---|---|
| Nuraghe polilobato | 669 | 666 | **99.6%** |
| Nuraghe complesso | 646 | 71 | **11.0%** |
| Nuraghe monotorre | 2991 | 112 | 3.7% |
| Nuraghe | 2628 | 26 | 1.0% |

Per-source contribution:

```sql
... count(*) FILTER (WHERE n_txt IS NOT NULL) txt, (WHERE n_lob IS NOT NULL) lobato, (WHERE n_lin IS NOT NULL) lineage ...
```

| tipologia | n | descr text | lobato | lineage towers | total extractable |
|---|---|---|---|---|---|
| Nuraghe polilobato | 669 | 483 | 99 | 666 | 666 |
| Nuraghe complesso | 646 | 52 | 15 | 7 | 70 |

**BONUS FINDING — `lineage->>'towers'`**: 757 rows carry an explicit total tower count (`tower_source` = "Nurnet's data TipoSA (MergeSvU18Gen2025, 2yr merge)"): **666/669 polilobato (99.5%, values 2:258, 3:212, 4:106, 5:90)**, 7/646 complesso (all value 6), 84/2991 monotorre (value 1). Verified as TOTAL tower counts (Serbissi "torre centrale + tre torri aggiunte" → towers=4; Santu Antine → 4; Leporada quadrilobato → 5). The polilobato typology itself is a 2025 reclassification: 638 polilobato carry `reclass_from: "Nuraghe Complesso"`, 15 from "Complex nuraghe", 75 monotorre reclassed from Complesso.
Caveat: descriptions using the "una torre centrale + N torri aggiunte" idiom (180 polilobato, 13 complesso) need +1 on the extracted "N" to get the total; the max-only v2 value under-counts those by 1.

### famiglia / carattere / grouping_type

```sql
SELECT famiglia, count(*) FROM nurnet.sito WHERE tipologia LIKE 'Nuraghe%' GROUP BY 1 ORDER BY 2 DESC LIMIT 30;
```
`Nuraghi (all sub-types)` 7474 | `Tombe di Giganti` 11 | `Pozzi / Fonti sacre` 3 (total 7488)

```sql
SELECT carattere, count(*) FROM nurnet.sito WHERE tipologia LIKE 'Nuraghe%' GROUP BY 1 ORDER BY 2 DESC LIMIT 30;
SELECT grouping_type, count(*) FROM nurnet.sito WHERE tipologia LIKE 'Nuraghe%' GROUP BY 1 ORDER BY 2 DESC LIMIT 30;
```
Both: empty string = 7488 (no information). `nurnet.vocab_grouping_type` exists (necropoli, complesso, villaggio, santuario) but is unused for nuraghe rows.

---

## 3. MEMBER_COUNT

**`member_count` is NULL on every typology row** (all 13,099 `tipologia <> ''` rows); it is populated only on the 3,612 `tipologia=''` grouping rows (livello=2), range 0–38.

```sql
SELECT member_count IS NULL AS isnull, count(*) FROM nurnet.sito GROUP BY 1;
-- f|3612, t|13099
SELECT tipologia, count(*) FILTER (WHERE member_count IS NOT NULL) AS with_mc FROM nurnet.sito GROUP BY 1 HAVING count(*) FILTER (WHERE member_count IS NOT NULL)>0;
-- only '' (empty tipologia) | 3612, min 0 max 38
```

`nurnet.membership` (columns: membro_codice_nur, insieme_codice_nur, source): 5,848 rows, 1,916 distinct insiemi, 5,848 distinct members (each member appears in exactly one insieme). Members-per-insieme distribution:

```sql
SELECT n_members, count(*) AS n_insiemi FROM (
  SELECT insieme_codice_nur, count(*) AS n_members FROM nurnet.membership GROUP BY 1) x GROUP BY 1 ORDER BY 1;
```
2:1217, 3:317, 4:160, 5:67, 6:43, 7:31, 8:21, 9:12, 10:7, 11:10, 12:5, 13:7, 14:1, 15:1, 16:2, 17:2, 18:2, 20:2, 21:4, 22:1, 23:1, 31:1, 37:1, 38:1

**member_count = actual membership row count, 100% verified:**

```sql
SELECT count(*) AS n_sites_with_mc,
 count(*) FILTER (WHERE ms.actual = s.member_count) AS match,
 count(*) FILTER (WHERE ms.actual <> s.member_count) AS mismatch
FROM nurnet.sito s
JOIN (SELECT insieme_codice_nur, count(*) actual FROM nurnet.membership GROUP BY 1) ms
  ON ms.insieme_codice_nur = s.codice_nur
WHERE s.member_count IS NOT NULL;
-- 1916 | 1916 match | 0 mismatch
```

**BUT it is NOT "number of member towers".** Insiemi are multi-monument clusters (nuraghe + tombe + pozzi in the same archaeological area); the insieme rows themselves have empty tipologia. E.g. NUR03046900: member_count=8, members = 3 nuraghe (NUR00453100 Nuraghe Capiabi, NUR01136800 Nuraghe Muttas Nieddas, NUR02325800 Nuraghe Berritta Furriada) + 5 Tombe di Giganti. Other examples: NUR03047000 (mc=3: Nuraghe Nuratzolu complesso + Nuraghe Funtana 'e Posada monotorre + Nuraghe Cumbid'e Meba), NUR03047500 (mc=3: Nuraghe Cracasci + Nuraghe Minda Maiori polilobato + Nuraghe Cracasci duplicate name). The largest insiemi (38, 37, 31 members) are Domus de Janas necropoli.
Membership coverage of nuraghe typologies: 906 monotorre, 214 polilobato, 189 complesso appear as members of some insieme. Verdict: **member_count cannot be used as a tower count; use `lineage->>'towers'` instead.**

---

## 4. LIVELLO

```sql
SELECT livello, count(*) FROM nurnet.sito GROUP BY 1 ORDER BY 1;
-- 1|13056   2|3655
SELECT livello, CASE WHEN tipologia='' THEN '(empty)' ELSE tipologia END, count(*) FROM nurnet.sito GROUP BY 1,2 ORDER BY 3 DESC;
```
- `livello=1` (13,056): all real typology rows — Nuraghe monotorre 2991, Nuraghe 2628, Domus de Janas 2525, Tomba dei Giganti 1542, polilobato 669, complesso 646, non classificato 375, … So **all 5 core typologies are livello=1**.
- `livello=2` (3,655): 3,612 with empty tipologia (the insiemi/grouping records, all with member_count) + 43 settlement rows (Villaggio nuragico 28, Capanna 9, Insediamento sparso 6).

Sample livello=2 rows (these have no tipologia — the query `WHERE livello=2 AND tipologia IN (...)` returned 0 rows):

```sql
SELECT codice_nur, nome, tipologia, livello, member_count, famiglia, grouping_type, lineage
FROM nurnet.sito WHERE livello=1 LIMIT 5;
```
| codice_nur | nome | tipologia | liv | famiglia | lineage (excerpt) |
|---|---|---|---|---|---|
| NUR00048200 | Nuraghe Simoneddu | Nuraghe | 1 | Nuraghi (all sub-types) | {"code":"NUR482","confidenza":"Likely (name+comune)","id_cluster":"NUR-01309","dim_cluster":5} |
| NUR00049200 | Nuraghe e domus de janas Marajana I e II | Domus de Janas | 1 | Domus de Janas | {"code":"NUR492","confidenza":"Singleton","dim_cluster":1} |
| NUR00051000 | Nuraghe Meddaris | Nuraghe monotorre | 1 | Nuraghi | {"code":"NUR510","dim_cluster":5} |
| NUR00052200 | Nuraghe Mura Urpia | Nuraghe monotorre | 1 | Nuraghi | {"code":"NUR522","dim_cluster":4} |
| NUR00052800 | Nuraghe Leporada | Nuraghe polilobato | 1 | Nuraghi | {"code":"NUR528","towers":5,"dim_cluster":6,"reclass_from":"Nuraghe Complesso","tower_source":"Nurnet's data TipoSA…"} |

Also: `lineage` keys (14609 rows each): raw_tipologia, code, confident, confidenza, dim_cluster, id_cluster, categoria_nurnet; towers/reclass_from/tower_join/tower_source on 757; nota/src/tipologia_orig on 186; promote_note 146; needs_review 19.

---

## 5. MATERIAL (recorded building stone)

```sql
SELECT count(*) n, materiale FROM nurnet.sito
WHERE tipologia IN ('Nuraghe monotorre','Nuraghe','Nuraghe polilobato','Nuraghe complesso','Nuraghe non classificato')
GROUP BY materiale ORDER BY n DESC, materiale LIMIT 42;
```

| n | materiale |
|---|---|
| 2964 | Non determinato |
| 2490 | (empty/NULL) |
| 681 | Basalto |
| 363 | Granito |
| 288 | Trachite |
| 232 | Calcare |
| 54 | Arenaria |
| 35 | Scisto |
| 29 | Marna |
| 24 | Andesite |
| 17 | Trachite e Calcare |
| 13 | Basalto e Calcare |
| 11 | Granito e Porfido |
| 11 | Porfido |
| 11 | Riolite (Liparite) |
| 10 | Trachite e granito |
| 9 | Basalto e Trachite |
| 8 | Basalto e Arenaria |
| 6 | Arenaria e Calcare |
| 5 | Calcare e Scisto |
| 5 | Granito, Basalto, Porfido |
| 5 | Tufo (Ignimbrite) |
| 3 | Dolomia |
| 3 | Granito e Arenaria |
| 3 | Granito e Scisto |
| 3 | Selce |
| 2 | Arenaria e Marna |
| 2 | Basalto e Granito |
| 2 | Basalto e Marna |
| 2 | Basalto, Arenaria, Calcare |
| 2 | Granito e Calcare |
| 1 | (Andesite e Basalto, Arenaria e Scisto, Basalto e Porfido, Basalto/Trachite/Calcare, Calcare e Marna, Calcare/Dolomia/Basalto, Calcare/Marna/Ignimbrite, Granito/Scisto/Calcare, Granodiorite, Marna e Scisto, Scisto e Porfido) |

Only 1,855 of 7,309 (25.4%) have a usable stone value; 2964 are "Non determinato" and 2490 empty. Usable values: Basalto 681 (37%), Granito 363, Trachite 288, Calcare 232, Arenaria 54, Scisto 35, Marna 29, Andesite 24, mixed/other ~149.

---

## 6. LITHOLOGY

**Legend: FOUND** — not in nurnet.vocab_* (those are tipologia/famiglia/grouping_type vocabs: `vocab_tipologia(code,famiglia,label)`, `vocab_famiglia(code,label,lvl)`, `vocab_grouping_type(code,label)`; no lithology entries). The liv_2 → rock-name mapping lives in **`d1_dev.arricchimento_siti`** (columns uid, source_id, lito_cod, litologia, lito_famiglia, lito_semplice, uso_suolo, dist_corso_m, dist_sorgente_m, dist_costa_m, comune_confine, cistat, comune_da, dens_abitanti, dens_ovini, dist_nuraghe_m, dist_tomba_m, dist_domus_m, dens_nur):

```sql
SELECT lito_cod || ' | ' || lito_famiglia || ' | ' || lito_semplice || ' | ' || left(litologia,110)
FROM d1_dev.arricchimento_siti WHERE lito_cod IS NOT NULL AND lito_cod <> ''
GROUP BY 1, lito_cod, lito_famiglia, lito_semplice, litologia ORDER BY lito_cod;
```

| liv_2 | famiglia | semplice | detail (abbreviated) |
|---|---|---|---|
| A1.1 | Rocce eruttive | Graniti e subordinatamente dioriti | Leucograniti, Leucomicrograniti, Graniti s.l., Leucosienograniti… |
| A1.2 | Rocce eruttive | Graniti… | Monzograniti, Leucomonzograniti… |
| A1.3 | Rocce eruttive | Graniti… | Granodioriti, Tonaliti granodioritiche… |
| A1.4 | Rocce eruttive | Graniti… | Tonaliti, Tonaliti granodioritiche… |
| A1.5 | Rocce eruttive | Graniti… | Gabbri, Quarzogabbri, Dioriti, Noriti… |
| A1.6 | Rocce eruttive | Graniti… | Sieniti, Episieniti… |
| A2.1 | Rocce eruttive | Trachiti, lipariti e relativi tufi | Rioliti e Riodaciti |
| A2.2 | Rocce eruttive | Trachiti, lipariti… | Daciti |
| A2.3 | Rocce eruttive | Basalti e brecce andesitico-basaltiche | Basalti alcalini, Trachibasalti, Hawaiiti… |
| A2.4 | Rocce eruttive | Andesiti e relative brecce piroclastiche | Andesiti e Andesiti basaltiche |
| A2.5 | Rocce eruttive | Basalti e brecce… | Basalti, Basalti andesitici |
| A2.6 | Rocce eruttive | Basalti e brecce… | Rocce ultrabasiche, Basaniti |
| A2.7 | Rocce eruttive | Trachiti, lipariti… | Trachiti, Latiti |
| A3.1 | Rocce eruttive | Porfidi e porfiriti | Filoni e ammassi acidi (quarzo, riolitici, pegmatitici, aplitici…) |
| A3.2 | Rocce eruttive | Porfidi e porfiriti | Filoni e ammassi basici e intermedio-basici |
| B1.1 | Rocce metamorfiche | Gneiss, migmatiti, micascisti e filladi | Metarioliti, Metariodaciti, "Porfiroidi"… |
| B1.2 | Rocce metamorfiche | Gneiss… | Migmatiti acide, Ortogneiss… |
| B1.3 | Rocce metamorfiche | Gneiss… | Migmatiti basiche, Eclogiti, Anfiboliti… |
| B1.4 | Rocce metamorfiche | Gneiss… | Metagabbri, Metadoleriti, Metavulcaniti basiche |
| B2.1 | Rocce metamorfiche | Gneiss… | Filladi, Micascisti, Gneiss, Miloniti, Quarziti… |
| B2.2 | Rocce metamorfiche | Marmi (calcari metamorfici) | Marmi, Marmi dolomitici, Metacalcari… |
| C1.1 | Rocce sedimentarie | Altro | Depositi terrigeni antropici… |
| C1.2 | Rocce sedimentarie | Ghiaie alluvionali e detriti di falda | Conoide e piana alluvionale… |
| C1.3 | Rocce sedimentarie | Ghiaie alluvionali e detriti di falda | Depositi legati a gravità (detriti di versante, frane…) |
| C1.4 | Rocce sedimentarie | Argille alluvionali e palustri | Depositi palustri, lacustri, lagunari… |
| C1.5 | Rocce sedimentarie | Arenarie e conglomerati | Depositi terrigeni litorali… |
| C1.6 | Rocce sedimentarie | Argille alluvionali e palustri | Depositi terrigeni marini (siltiti, argilliti…) |
| C1.7 | Rocce sedimentarie | Sabbie dunari | Depositi eolici… |
| C1.8 | Rocce sedimentarie | Arenarie e conglomerati | Depositi fluvio-deltizi… |
| C2.1 | Rocce sedimentarie | Calcari e dolomie | Depositi carbonatici lacustri e lagunari… |
| C2.2 | Rocce sedimentarie | Calcari e dolomie | Depositi carbonatici marini (Marne, Calcari…) |
| C3.1 | Rocce sedimentarie | Alternanze di marne silicee, arenarie e tufi vulcanici | Depositi vulcano-sedimentari… |
| Lg | Altro | Altro | Laghi |
| (D1.1, C1.9, Cn) | — | — | **NOT in legend** (233 + 41 + 25 = 299 polys, 0.6% of area) |

`sorgenti` schema table `nurnet.sorgenti` is just water springs (id, nome, comune, prov, geom Point 4326) — nome is empty; NOT a lithology legend. Same litologia layer also exists as `sorgenti_dev.litologia` (identical 3-column copy: id, liv_2, geom).

**Lithology layer facts:**

```sql
SELECT column_name FROM information_schema.columns WHERE table_schema='nurnet' AND table_name='litologia';  -- id, liv_2, geom
SELECT f_table_name, type, srid FROM geometry_columns WHERE f_table_name='litologia';                      -- MULTIPOLYGON, 4326
SELECT ST_Extent(geom)::text FROM nurnet.litologia;   -- BOX(8.13086161 38.85909587, 9.82879544 41.31321045)
SELECT (sum(ST_Area(geom::geography))/1000000.0)::numeric(12,0) FROM nurnet.litologia;  -- 24102 km2
```
47,780 polygons, MULTIPOLYGON/4326, full Sardinia coverage (24,102 km²), 138 invalid geometries (ring self-intersections).

**Sites with/without lithology intersect:**

```sql
SELECT count(*) AS core5_sites,
 count(*) FILTER (WHERE EXISTS (SELECT 1 FROM nurnet.litologia l WHERE ST_Intersects(l.geom, s.geom))) AS with_litho,
 count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM nurnet.litologia l WHERE ST_Intersects(l.geom, s.geom))) AS no_litho
FROM nurnet.sito s
WHERE s.tipologia IN ('Nuraghe monotorre','Nuraghe','Nuraghe polilobato','Nuraghe complesso','Nuraghe non classificato');
-- 7309 | 7307 | 2
```
Only 2 sites miss: NUR00580002 "nuraghe Oes" (Giave) and NUR02674000 "nuraghe Santu Antine" (Torralba) — both at POINT(~8.462, ~40.285), a small gap between polygons near the classic Santu Antine area.

**BONUS — `d1_dev.arricchimento_siti` is a precomputed per-site enrichment**: joining on `source_id = s.lineage->>'code'` gives 5,152 of 7,309 core sites (70.5%) with lito_cod (per-site bedrock), uso_suolo, dist_costa_m, dist_sorgente_m, dist_corso_m, dist_nuraghe_m, dist_tomba_m, dens_nur, dens_abitanti, dens_ovini.

**BONUS — per-site DTM elevation EXISTS** (`d1_dev.quote_dtm10`: uid, source_id, quota_m, tassello=source tif like `dtm10_535000_4370000.tif`; `d1_dev.quote_dtm_ras`: uid, source_id, quota_m, esito='DTM_RAS'), 10,662 rows each. Join on `source_id = s.lineage->>'code'`: **5,136/7,309 core sites (70.3%)** have a 10 m-DTM quota. Agreement with recorded `altitudine` over 5,345 common sites: mean |diff| = 4.5 m, corr = 0.9936 (altitudine IS the DTM sample). No raster type is loaded in the DB (`raster_columns` view does not exist — postgis_raster extension absent); only per-site scalars.

---

## 7. POPULATION

```sql
SELECT count(*) AS comuni, sum(ab_nur_min) s_min, sum(ab_nur_cen) s_cen, sum(ab_nur_max) s_max,
 sum(nuraghi) s_nuraghi, sum(km2) s_km2, sum(abitanti_2026) s_abit2026
FROM nurnet.popolazione_nuragica;
-- 372 | 250014 | 300006 | 399953 | 8161 | 23919.63 | 1511707
SELECT round(min(dens_nur_cen)::numeric,3), round(avg(dens_nur_cen)::numeric,2), round(max(dens_nur_cen)::numeric,2)
FROM nurnet.popolazione_nuragica WHERE dens_nur_cen IS NOT NULL;  -- 0.000 | 12.55 | 68.9
```

Columns: code, comune, geom (MULTIPOLYGON 4326), km2, abitanti_2026, dens_2026, nuraghi, ab_nur_min, ab_nur_cen, ab_nur_max, dens_nur_cen, rapporto_nur_su_2026.

Summaries: ab_nur_min 250,014 (avg 672.1, min 31, max 9,068); ab_nur_cen 300,006 (avg 806.5, min 37); ab_nur_max 399,953 (avg 1,075.1); nuraghi sum 8,161; area sum 23,919.63 km²; abitanti_2026 sum 1,511,707.

Sample rows (top by nuraghi):

```sql
SELECT code, comune, km2, abitanti_2026, dens_2026, nuraghi, ab_nur_min, ab_nur_cen, ab_nur_max, dens_nur_cen
FROM nurnet.popolazione_nuragica ORDER BY nuraghi DESC LIMIT 5;
```
| comune | km2 | ab2026 | nuraghi | ab_min | ab_cen | ab_max | dens_nur_cen |
|---|---|---|---|---|---|---|---|
| Chiaramonti | 98.76 | 1494 | 185 | 5667 | 6801 | 9068 | 68.9 |
| Ozieri | 246.16 | 9559 | 165 | 5055 | 6065 | 8087 | 24.6 |
| Alghero | 225.40 | 41765 | 140 | 4289 | 5146 | 6862 | 22.8 |
| Sassari | 547.76 | 120231 | 129 | 3952 | 4742 | 6323 | 8.7 |
| Paulilatino | 103.93 | 2038 | 128 | 3921 | 4705 | 6274 | 45.3 |

Comparison against sito: sum(nuraghi)=8,161 vs nuraghe-family sites in sito: core5 7,309; + Nuraghe scomparso 153 + Nuraghe particolare 26 + Proto-nuraghe 239 = 7,727 (famiglia 'Nuraghi (all sub-types)' = 7,474). The comune table counts ~5.6% more nuraghi than the site table — consistent but not identical (extra records presumably from other sources/counts).

---

## 8. COAST

```sql
SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='nurai_nav' ORDER BY 1,2;
```
Tables: coast_seg(geom), coastline(geom), foci(area, geom, dist_coast), nuraghi(codice_nur, nome, comune, tipologia, dist_costa_m, geom), reticolo(id, area, classid, shape_leng, geom), reticolo_seg(...id), risultati(codice_nur, nome, comune, dist_costa_m, dist_foce, area_foce, dist_stagno), stagni(id, geom).

```sql
SELECT count(*) rows, string_agg(DISTINCT geometrytype(geom),',') gtypes, min(ST_SRID(geom)) srid,
 ST_Extent(geom)::text extent_3003,
 round(sum(ST_Length(ST_Transform(geom,4326)::geography))::numeric,0) total_len_m
FROM nurai_nav.coastline;
-- 641 | LINESTRING | 3003 | BOX(1426642.64 4301309.03, 1570233.53 4573602.50) | 2,318,709 m
SELECT count(*), min(ST_SRID(geom)),
 round(sum(ST_Length(ST_Transform(geom,4326)::geography))::numeric,0),
 round(avg(ST_Length(ST_Transform(geom,4326)::geography))::numeric,0),
 min(ST_Length(ST_Transform(geom,4326)::geography))::int, max(ST_Length(ST_Transform(geom,4326)::geography))::int
FROM nurai_nav.coast_seg;
-- 241,976 | 3003 | 2,318,709 m | mean 10 m | 1 m | 1298 m
```
- coastline: 641 LINESTRING, SRID **3003** (Monte Mario Gauss-Boaga, metres), total length **2,318.7 km** (Sardinia's coastline ≈ 1,849 km mainland coast + islands — plausible).
- coast_seg: 241,976 segments, identical total 2,318.7 km — coastline split into ~10 m segments for pathing (mean 10 m). Usable as a navigation graph edge source.

**foci are NOT general river mouths** — they are 61 points restricted to 3 pilot study areas: `area` IN ('Posada' 15 pts, 'Sinis' 4, 'Tertenia' 42), each with dist_coast. E.g. Posada points along the Posada river valley (WKT 9.77/40.58 … 9.74/40.69). They are foce/mouth sample points for the pilot proximity analysis.
`nurai_nav.nuraghi` = 256 nuraghe with dist_costa_m (min 24 m, avg 2,199 m, max 4,957 m) and `nurai_nav.risultati` = the same 256 with dist_costa_m, dist_foce, area_foce, dist_stagno — a completed coastal-proximity pilot for Posada/Sinis/Tertenia only. Also `reticolo`/`reticolo_seg` (river network, classid + shape_leng, same 3 areas) and `stagni` (ponds).

---

## 9. EXTENTS / VALIDITY

```sql
SELECT 'nurnet.sito.geom' AS layer, count(*), min(ST_SRID(geom)) srid, ST_Extent(geom)::text,
 count(*) FILTER (WHERE NOT ST_IsValid(geom)) invalid, count(*) FILTER (WHERE ST_IsEmpty(geom)) empty
FROM nurnet.sito WHERE geom IS NOT NULL
UNION ALL
SELECT 'nurnet.litologia', count(*), min(ST_SRID(geom)), ST_Extent(geom)::text,
 count(*) FILTER (WHERE NOT ST_IsValid(geom)), count(*) FILTER (WHERE ST_IsEmpty(geom)) FROM nurnet.litologia
UNION ALL
SELECT 'nurai_nav.coastline', count(*), min(ST_SRID(geom)), ST_Extent(geom)::text,
 count(*) FILTER (WHERE NOT ST_IsValid(geom)), count(*) FILTER (WHERE ST_IsEmpty(geom)) FROM nurai_nav.coastline
UNION ALL
SELECT 'nurnet.sito.geom_footprint', count(*), min(ST_SRID(geom_footprint)), ST_Extent(geom_footprint)::text,
 count(*) FILTER (WHERE NOT ST_IsValid(geom_footprint)), count(*) FILTER (WHERE ST_IsEmpty(geom_footprint))
FROM nurnet.sito WHERE geom_footprint IS NOT NULL;
```

| layer | rows | SRID | extent | invalid | empty |
|---|---|---|---|---|---|
| nurnet.sito.geom (Point) | 16,711 | 4326 | BOX(8.1650485 38.88361944, 9.820430556 41.2508253) | 0 | 0 |
| nurnet.sito.geom_footprint (Polygon) | 699 (of 16,711) | 4326 | BOX(8.208638889 38.90581944, 9.74874 41.2508253) | 0 | 0 |
| nurnet.litologia (MultiPolygon) | 47,780 | 4326 | BOX(8.13086161 38.85909587, 9.82879544 41.31321045) | **138** | 0 |
| nurai_nav.coastline (LineString) | 641 | 3003 | BOX(1426642.64 4301309.03, 1570233.53 4573602.50) [= 8.16/38.90 – 9.83/41.34 in 4326] | 0 | 0 |

Only caution: the 138 invalid lithology polygons (ring self-intersections) — wrap intersects with ST_MakeValid or use ST_Intersects which tolerates via bounding; footprints exist for only 699 sites (monument footprints, rare).

---

## 10. DESCR CONTENT

Polilobato (5 full):

1. **NUR00057500 Nuraghe Sianeddu**: "Nuraghe complesso con mastio e due torri laterali collegate da bastioni e con un cortile. Secondio Usai il nuraghe avrebbe forse solo un cortile e nessuna torre aggiunta. Costruito in basalto. Tracce di un insediamento con strutture affioranti. Il nuraghe non è segnato sulla mappa dell'IGM."
2. **NUR00057600 Nuraghe Caombus**: "Nuraghe complesso con architettura incerta, secondo Usai il nuraghe è composto da una torre centrale e un cortile con tre torri laterali. Costruito in basalto, intorno tracce di un insediamento."
3. **NUR00057900 Nuraghe Marghini Grutzu**: "Nuraghe complesso con mastio e due torri laterali collegate da bastioni che racchiudono un cortile. Costruito in basalto. Tracce di un insediamento."
4. **NUR00060000 Nuraghe Zafferano**: "Nuraghe complesso del tipo a tancato, con due torri e un cortile in mezzo"
5. **NUR00065900 Nuraghe Serbissi**: "Nuraghe complesso con una torre centrale e bastioni con tre torri aggiunte. Il mastio conserva parte del piano superiore. Il nuraghe è protetto da un antemurale e da un declivio naturale. Resti di un insediamento. Nelle vicinanze si trovano due Tombe di Giganti"

Complesso (5 full):

1. **NUR00190000 Nuraghe Serra Nuarxis I**: "Nuraghe complesso formato da un mastio e probabilmente da altre due torri. Purtroppo la struttura originaria è nascosta da un vistoso crollo e dalla presenza di una folta vegetazione. Addossati al mastio, in posizione frontale, si intravedono le strutture di due probabili torri. A nord est è visibile un ambiente rettangolare realizzato in opera ciclopica…"
2. **NUR00250000 Nuraghe Nuraxi Figus**: "nuraghe complesso costruito con la locale roccia vulcanica. In gran parte ricoperto dalla vegetazione e nascosto dal crollo, si individuano tratti murari delle torri che componevano l'edificio. Una porzione è interessata da scavi clandestini. ; Alla base del colle…"
3. **NUR00250100 Nuraghe Su Arci**: "Nuraghe complesso di cui sono evidenti solo alcuni tratti murari delle torri e probabilmente di un antemurale…"
4. **NUR00253600 Nuraghe Preri Maseru o Feminedda**: "Nuraghe a prima vista monotorre, in realtà complesso con strutture interrate… A S e SO si notano cortine murarie di forma circolare che potrebbero appartenere ad altre due torri."
5. **NUR00309601 Nuraghe 'E Mesu**: "Nuraghe complesso costruito in pietra calcarea, probabilmente costituito da una torre principale e due torri aggiunte con cortile. Tracce di un insediamento."

Long descriptions (>500 chars, 3):

1. NUR02432600 Oliena-Nuraghe Santa Diliga (Nuraghe particolare, 1,518 chars) — narrative/landscape text, no tower counts.
2. NUR00413400 Nuraghe Monte Idu (Nuraghe, 1,128 chars) — **contains embedded Nurnet XML**: `pecode="NUR" typedescr="Nurnet - sito archeologico"><descr>…</descr>…` (raw export fragment leaked into descr_it).
3. NUR02673700 Reggia nuragica Santu Antine (polilobato, 856 chars): "…consta di una torre centrale con altezza residua di 17,55 m e bastioni con tre torri aggiunte che incorporano un grande cortile con pozzo… Le torri secondarie sono collegate tramite corridoi su due piani. Il nuraghe è costruito in basalto…" (lineage towers=4 — matches "1 centrale + 3 aggiunte").

Canonical idioms seen: "torre centrale/principale + N torri aggiunte/laterali/secondarie", "a tancato" (2 towers + courtyard), "bilobato/trilobato/quadrilobato/tetralobato", "N torri in asse", "almeno N torri", "probabile/possible N torri" (uncertainty words are common). Plus one data-hygiene issue: some descr_it contain raw XML fragments.

---

## 11. SOURCE DATASETS

```sql
SELECT source_code, count(*) FROM nurnet.sito WHERE tipologia LIKE 'Nuraghe%' GROUP BY 1 ORDER BY 2 DESC;
-- (empty) | 7476 ; lotto2 | 11 ; Dorgali | 1
```
Same for the 5 core: (empty) 7,297 | lotto2 11 | Dorgali 1. Provenance is essentially absent in source_code; the real provenance is in `lineage->>'tower_source'` / `raw_tipologia` (Nurnet's data TipoSA merge) and the `sorgenti*` schemas (`sorgenti.sardegna_archeologica` has a `litologia` column; `sorgenti.wikipedia_nuraghi`, `sorgenti.maxia`, `sorgenti.meloni`, `sorgenti.tanda`, `sorgenti.castaldi`, `sorgenti.cicilloni`, `sorgenti.conti`… etc.). `nurnet.fonte` and `nurnet.fonte_record` are both EMPTY (0 rows) — no bibliographic references loaded.

`stato` for the 5 core: (empty) 2490, non determinato 2336, parzialmente visibile 676, visibile 557, rilevabile 337, tracce esigue 316, discreto 268, buono 150, non determinabile 82, scomparso 64, gestito 33.

---

## DEM check (as instructed)

```sql
SELECT table_schema, table_name FROM information_schema.tables
WHERE table_schema NOT IN ('pg_catalog','information_schema')
AND (table_name ~* 'dem|dtm|elev|quota|altimet|slope|terrain' OR table_name ILIKE '%dem%');
```
Result (14 rows, all readable, no permission-denied schemas encountered):
`d1_dev.quote_dtm10`, `d1_dev.quote_dtm_ras`, and the same two tables in `d1_prod_bak_20261029_1637`, `d1_prod_bak_20261101_0821`, `d1_prod_bak_20261103_0834`, `d1_test_bak_20261029_1633`, `d1_test_bak_20261101_0817`, `d1_test_bak_20261103_0830`.

Verdict: **no DEM raster in the DB** (no raster_columns — postgis_raster not installed), but per-site elevation quotas sampled from a 10 m DTM and from DTM_RAS exist in `d1_dev.quote_dtm10` / `d1_dev.quote_dtm_ras` (10,662 rows each; join `source_id = sito.lineage->>'code'`; 70.3% of core sites covered; corr 0.9936 with `altitudine`). Slope/terrain derivatives are NOT present; the original `dtm10_*.tif` tiles are named in `tassello` but are outside the DB.

## Modelling feasibility notes

1. Tower counts: use `lineage->>'towers'` (666 polilobato = 99.5%); for complesso only 70/646 (10.8%) derivable from descr_it — complesso is effectively tower-count-free; monotorre is 1 by definition (2,991 sites).
2. `member_count` is a cluster-size of mixed monuments, NULL on all typology rows — not a tower count.
3. Building stone recorded for only 25% of core sites; but site bedrock can be assigned for 7,307/7,309 sites via the lithology layer (legend in `d1_dev.arricchimento_siti`), and 70% already have a precomputed lito_cod + distance/proximity covariates there.
4. Elevation: no raster, but 70% per-site DTM quota available; slope would require the external dtm10 tifs.
5. Coastline usable for distance computation (2,318.7 km, 10 m segments, SRID 3003); foci/nav analysis exists only for 3 pilot areas (Posada, Sinis, Tertenia; 256 nuraghe).
6. descr_it quality: 63.8% coverage overall; contains uncertainty hedges and some raw XML fragments.

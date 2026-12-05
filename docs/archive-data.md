# La Linia 2026: statická datová vrstva

Používejte [manifest](../data/archive/manifest.json) jako katalog dat. Datovou vrstvu lze servírovat z kořene GitHub Pages; všechny JSON jsou statické, bez API nebo VPS. Původní `data/live.json`, další vstupy v `data/` a složka `old/` nejsou součástí migrace.

## Co už bylo v repozitáři

Při auditu větve `main` na revizi `7be5570d754c625706f5c59eaeae87ce0376c8eb` existovaly:
- `data/topology.json`, `rules.json`, `checkpoint.json`, `captures.json`, `live.json` a `sync-status.json`: původní datová vrstva. `live.json` obsahuje 1 045 zabrání; `captures.json` mimo `archive/` je jiný, starší 500řádkový zdroj. Nepoužívejte ho jako úplnou archivní historii.
- `data/archive/`: export auditovaného sešitu. Přehled v manifestu udává sloupce a počty. Jména listů jsou v [sešitu](https://docs.google.com/spreadsheets/d/1LPh6qHEi9pcGv_Cg1D9q0GpL8NsIJStdrpujHEcITlk/edit) očíslovaná stejně. Kompletní byly číselníky, zabrání, chronologie, decay, metro, denní a týmové tabulky, držení, souboje i územní změny.
- Minutový export byl rozdělen do 21 souborů `timeline-NNNNN.json`, s hlavičkou pouze v prvním. Záznamy 0–20 160 byly souvislé. Tyto odvozené soubory nahrazuje `timeline-changes.json`; jsou stále dohledatelné ve výchozí revizi.
- `train.json` měl jen 35 smíšených řádků, nikoli celý vlakový list. Opravený soubor má 35 zabrání **a** 42 uzamčení se stejnou hlavičkou a typy buněk jako dříve.

Chyběl manifest, časový vývoj jízdenek, efektivita jízdenek, počty držených spojnic v časové řadě a samostatný koncový stav mapy. Tyto údaje doplňuje nový export. Stávající listy zůstávají na stejných URL (kromě nahrazených minutových fragmentů).

## Jednotky, identifikátory a časy

- Herní interval: **2026-11-21T03:00:00+01:00 až 2026-12-05T03:00:00+01:00**, kalendář `Europe/Prague`. Herní den 1 začíná při startu; intervaly dnů jsou zleva uzavřené a zprava otevřené. Den 0 je pouze značka závěru.
- Nové soubory používají čísla pro ID týmů, zastávek a spojnic, počty a body; chybějící údaje mají `null`. ID události jsou řetězce: `C*` zabrání, `D*` decay, `L*` vlakové uzamčení, `M*` metro. Starší číselná ID jednotlivých herních zabrání nezaměňujte s chronologickými `C*`. ID územní změny např. `C0001:A4` odkazuje na řádek chronologie a tým 4.
- Týmy v grafech: 6 Yakuza, 3 Cosa Nostra, 4 Zemunski klan, 5 Spiriti, 2 Los Bandidos. Barvy v `teams.json` jsou oficiální. Při shodě skóre je pořadí sdílené (např. 1, 1, 3).
- Nové přesné časové značky jsou ISO 8601 s offsetem. V původních maticích je český lokální formát `YYYY-MM-DD HH:mm:ss`; celý herní interval má offset +01:00. `events.json` je v auditovaném pořadí: při shodě času zachovat index řádku, neřadit podle textového ID. Pozorovaný čas zabrání je ve sloupci „Původní čas“. Metro, decay a vlaková uzamčení nemají přímo pozorované přesné časy připsání; podrobnosti ve sloupci „Jistota“.
- Stávající `header_then_rows` tabulky jsou kompatibilní s původním exportem: řádek 0 je hlavička, běžné číselné buňky mohou být řetězce s desetinnou čárkou. Pro normalizaci známého numerického sloupce: `v == null || v === '' ? null : Number(String(v).replace(',', '.'))`. Nepoužívat tuto konverzi na názvy, identifikátory událostí či čas. Starší sloupce označené „JSON“ obsahují JSON zakódovaný jako řetězec.

## Soubory a schémata

Manifest u každého souboru uvádí účel, layout, počet záznamů, bajty, SHA-256 a zdroj. U tabulek uvádí všechny sloupce a číslo listu. Stávající:
- `teams.json`, `stations.json`, `edges.json`: číselníky a geometrie. `captures.json`: původní záznamy, včetně původního JSON v posledním sloupci.
- `events.json`: 1 986 událostí se změnami skóre a výsledným stavem pro každý tým. `tram.json`, `train.json`, `metro.json`, `decay.json`: detaily podle druhu události.
- `territory.json`: 1 720 změn komponent; stavy před/po, velikosti, členové, bonusy a vazby na `events.json`. Časová řada celkových územních metrik je v `timeline-changes.json`.
- `daily.json`, `team-stats.json`, `activity.json`, `leadership.json`, `results.json`: denní a agregované statistiky, hodiny/velikost skupin, přechody vedení a oficiální vs. modelové výsledky. `duels.json`: směrované dvojice týmů a tramvajová převzetí. `station-stats.json`, `holding.json`: statistiky zastávek a intervaly držení; vlakový interval držení v této tabulce končí uzamčením, nikoli ztrátou bodů.

### timeline-changes.json

Objekt `{start, end, resolution_seconds, team_ids, fields, rows}`. Každý řádek je `[minute_offset, teamPatches]`; patch je `[team_id, ...values]` podle pořadí `fields`. První řádek obsahuje všechny týmy. Tým bez patche si drží poslední hodnoty. Konec se uvádí i bez změny; poznáte ho podle `end`. Čas řádku je `Date.parse(start) + minute_offset * 60000`. Není to přesný čas herní události: minuta zahrnuje události do vteřiny `:00` včetně.
- Body: `total`, `tram`, `train`, `metro`, `area`. Tramvajové body se rozpadají na `bound` (vázané), `decay` (trvalé z decay), `bonus` (trvalé první bonusy).
- Počty: `held` (tramvajové plus železniční stanice včetně uzamčených), `tram_held`, `train_held`, `components` (souvislá tramvajová území, včetně singletonů), `largest` (zastávek v největším), `edges` (oficiální spojnice, jejichž oba konce drží tým). `rank` = pořadí.
- Grafy kreslete schodově, s přenosem předchozí hodnoty až do dalšího patche. Nepoužívejte lineární interpolaci.

```js
const archive = new URL('./data/archive/', document.baseURI);
const load = async name => {
  const response = await fetch(new URL(name, archive));
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  return response.json();
};
const timeline = await load('timeline-changes.json');
const state = new Map();
const scoreIndex = timeline.fields.indexOf('total');
const yak = 6;
const points = timeline.rows.map(([minute, patches]) => {
  for (const [team, ...values] of patches) state.set(team, values);
  return {x: Date.parse(timeline.start) + minute * 60_000, y: state.get(yak)[scoreIndex]};
});
// points: epoch ms a skóre. Použijte schody s hodnotou drženou do další změny.
```

### tickets.json

- `daily_limit` = 120. `rows` používá pole `row_fields`: `time, action, event_id, game_day, teams`. Každý záznam v `teams`: `team_id, available_after, allocated_now, spent_today, cumulative_spent, unused_closed_now`. Všechna tato čísla, kromě ID, jsou počty jízdenek. Pro tým bez změny držte poslední známý stav. Stejná sekunda znamená zachovat pořadí řádků; příděl v 03:00 je před případným čerpáním téhož dne.
- `allocation`: vrací počet dostupných na 120 a uzavírá zbytek předchozího dne. `first`, `takeover`, `reinforce`: čerpání pozorované z tramvajového zabrání, v množství podle počtu hráčů. Vlak/metro/decay nic nečerpají a nevkládají nulové řádky. `closure`: analytický závěr, nikoli den 15 nebo nová dávka. Uzavírá poslední zůstatek bez tvrzení, že backend vydal zvláštní událost propadnutí.
- `daily`: řádky pro 14 × 5 kombinací: `game_day, team_id, allocated, spent, unused, cumulative_spent, utilization, spent_by_action, exhausted_at`. Využití je podíl 0–1, poslední čas je ISO nebo `null`. `spent_by_action` používá klíče prvního zabrání, převzetí, posílení, `train_capture` a `metro`. Neúspěšné nebo nezaznamenané pokusy nejsou známé.

### team-metrics.json

Pět objektů: `team_id`, `reconstructed_rank`, `max_score`, `rank_seconds` (příčky 1–5), `sole_lead_seconds`, `joint_lead_seconds`, `largest_lead`, `largest_gap_to_lead` (objekt `{points,time,event_id}` nebo `null`; náskok před nejlepším soupeřem, resp. ztráta na něj), `decay_count`, `train_losses`, `metro_points`, `gross_gains`, `gross_losses`, `net_score_change`, `tickets`. Doby v sekundách vycházejí z chronologie, ne z minutového zaokrouhlení.

Hrubé zisky a ztráty jsou součty kladných a absolutních záporných změn po jednotlivých bodových kategoriích, nikoli počty všech interních přesunů. Čistá změna je zisk minus ztráta. U celého období bez výchozích bodů je rovna konečnému stavu; jde o různé významy. `tickets` obsahuje přidělené, čerpané a nevyužité jízdenky, poměr využití, hrubé a čisté body z placených akcí na jízdenku, čisté body za celou hru na jízdenku a první zabrání/převzetí na jízdenku. `tickets.by_action` dělí stejné metriky podle vlastních akcí týmu: `count, spent, gross_positive, gross_loss, action_net` a jejich poměry na jízdenku (při nule `null`). Bodové dopady soupeřových akcí jsou v celkových metrikách, ne v efektivitě vlastních placených akcí.

### final-map.json

`time`, `station_fields`, `stations` (`station_id, team_id, value, capture_id`), `edge_fields`, `edges` (`edge_id, team_id`). Spojujte přes ID s číselníky. `value` = koncová herní hodnota držené stanice, nikoliv body; neobsazená stanice má hodnotu a tým `null`. Vlakové stanice si po uzamčení zachovají poslední tým. Barvu spojnice dostane tým, jehož jsou oba konce. Metro příděly jsou oddělené, nepřiřazují vlastnictví zastávek.

## Reprodukce a kontrola

Zdroj modelu je [ověřený sešit](https://docs.google.com/spreadsheets/d/1LPh6qHEi9pcGv_Cg1D9q0GpL8NsIJStdrpujHEcITlk/edit), jeho plná tabulková matice a auditovaný model z [archivu](https://drive.google.com/drive/folders/1a7LTaDxGutgMvkqyaABQSR4RgKGroqub). Přepočet herních pravidel se při webovém exportu nedělá. Pokud nemáte `model.json` a `matrices.json`, vytvoří je původní [skripty rekonstrukce](https://drive.google.com/file/d/11hMuj3YigwUhHGl_rKbESEpX020TgnKS/view) podle návodu v archivu. Pro přesnou historickou statistiku velikosti 21 původních fragmentů spusťte export nad předmigrační revizí. Bez fragmentů validuje skript celý auditovaný minutový vstup i nad současnou revizí.

```sh
python3 scripts/export_archive.py --model /cesta/model.json \
  --matrices /cesta/matrices.json --map /cesta/source/api_map.json \
  --out /tmp/lalinia-archive-data
node --test tests/archive-data.test.mjs
```

Volitelný `--live-checks` očekává JSON se třemi maticemi: `daily` (13/A1:W71), `results` (16/A1:Q6) a `minute_tail` (12/A20160:BU20162), v režimu Sheets `UNFORMATTED_VALUE`. Jde o nezávislou kontrolu živého sešitu při vydání, není to závislost webu.

[Validační report](../data/archive/validation.json) rozlišuje srovnání s původními formátovanými fragmenty oproti číselnému plnému exportu stejné věcné náplně. Známý rozdíl zůstává transparentně zachovaný: Zemunski klan **736 tram / 936 celkem** v modelu oproti oficiálním **737 / 937**. Bez ruční korekce.

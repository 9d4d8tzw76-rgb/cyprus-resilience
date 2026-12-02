"""Compute headline insights (EN + EL) from the cleaned data and inject everything into the dashboard template."""
import json, sys
import pandas as pd
O, TPL, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
COMPANY = sys.argv[4] if len(sys.argv) > 4 else "[Your company]"
d = json.load(open(f"{O}/dashboard_data.json"))
c = pd.DataFrame(d["communities"]); s = c[c.pop_coverage == "covered"]; P = s.population.sum()
b = pd.DataFrame(d["burn"], columns=["code", "year", "month", "ha"]).merge(c[["code", "district"]], on="code")
fires = pd.DataFrame(d["fires"]); q = pd.DataFrame(d["quakes"])
f = lambda n: f"{int(round(n)):,}"
fe = lambda n: f(n).replace(",", ".")          # Greek thousands separator
pe = lambda x, n=1: f"{x:.{n}f}".replace(".", ",")
DEL = {"Lefkosia": "Λευκωσία", "Larnaka": "Λάρνακα", "Lemesos": "Λεμεσός", "Pafos": "Πάφος", "Ammochostos": "Αμμόχωστος"}
y = b.groupby("year").ha.sum(); a, bb = y.loc[2016:2020].sum(), y.loc[2021:2025].sum()
big = fires.sort_values("ha", ascending=False).iloc[0]
big_share = 100 * big.ha / fires[fires.year == big.year].ha.sum()
lem = 100 * b[b.district == "Lemesos"].ha.sum() / b.ha.sum()
hi = s[s.risk_band.isin(["High", "Very high"])]; hi_lem = (hi.district == "Lemesos").sum()
hi_top = hi.sort_values("population", ascending=False).head(3)
far = s[s.km_to_station >= 10]; far_top = far.sort_values("population", ascending=False).head(3)
fh = s[s.km_to_hospital >= 30]; fh_top = fh.sort_values("population", ascending=False).head(3)
q4 = q[q.m >= 4]; off = 100 * q4.off.mean(); seis_top = s[s.seismic_pct >= 0.75]
names = lambda df, col: ", ".join(df[col])
en = [
    f"<b>Wildfire is getting bigger.</b> Mapped burnt area in 2021–25 was {f(bb)} ha, {bb/a:.1f}× the {f(a)} ha of 2016–20.",
    f"<b>One fire can define a season.</b> The {big.place_en} fire ({int(big.year)}) burnt {f(big.ha)} ha, {big_share:.0f}% of that year's mapped total. Plan for the single large event, not the average year.",
    f"<b>Lemesos carries half the burn.</b> {lem:.0f}% of all mapped burnt area since 2016 lies in Lemesos district, and {hi_lem} of the {len(hi)} High and Very high risk communities are there.",
    f"<b>{f(hi.population.sum())} people live in High or Very high risk communities</b> ({100*hi.population.sum()/P:.1f}% of residents). Most of these communities are small villages, but most of the people live in Lemesos suburbs such as {names(hi_top, 'name_en')}.",
    f"<b>Fire cover is wide, but thin at the edges.</b> With all 31 stations counted, {f(far.population.sum())} residents in {len(far)} communities ({100*far.population.sum()/P:.1f}%) live 10 km or more in a straight line from the nearest one. Largest: {names(far_top, 'name_en')}. Straight-line distance understates drive time; only the road network can show the real figure.",
    f"<b>Hospital access is the hidden gap.</b> {f(fh.population.sum())} residents in {len(fh)} communities live 30 km or more from a public hospital with A&amp;E. Largest: {names(fh_top, 'name_en')}.",
    f"<b>The seismic threat is mostly offshore.</b> {off:.0f}% of the {len(q4)} M4+ events since 2000 were at sea. {f(seis_top.population.sum())} residents live in the quarter of communities with the most M3+ shaking within 30 km.",
]
el = [
    f"<b>Οι πυρκαγιές μεγαλώνουν.</b> Η χαρτογραφημένη καμένη έκταση το 2021–25 ήταν {fe(bb)} εκτάρια, {pe(bb/a)} φορές τα {fe(a)} εκτάρια του 2016–20.",
    f"<b>Μία πυρκαγιά μπορεί να καθορίσει μια χρονιά.</b> Η πυρκαγιά του {int(big.year)} ({big.place}) έκαψε {fe(big.ha)} εκτάρια, το {big_share:.0f}% της χαρτογραφημένης έκτασης εκείνης της χρονιάς. Ο σχεδιασμός πρέπει να καλύπτει το μεγάλο συμβάν, όχι τη μέση χρονιά.",
    f"<b>Η Λεμεσός σηκώνει το μισό βάρος.</b> Το {lem:.0f}% της καμένης έκτασης από το 2016 βρίσκεται στην επαρχία Λεμεσού, όπως και {hi_lem} από τις {len(hi)} κοινότητες Υψηλού και Πολύ υψηλού κινδύνου.",
    f"<b>{fe(hi.population.sum())} άτομα ζουν σε κοινότητες Υψηλού ή Πολύ υψηλού κινδύνου</b> ({pe(100*hi.population.sum()/P)}% των κατοίκων). Οι περισσότερες είναι μικρά χωριά, αλλά οι περισσότεροι κάτοικοι ζουν σε προάστια της Λεμεσού όπως {names(hi_top, 'name_el')}.",
    f"<b>Η πυροσβεστική κάλυψη είναι ευρεία, αλλά αραιή στις άκρες.</b> Με όλους τους 31 σταθμούς, {fe(far.population.sum())} κάτοικοι σε {len(far)} κοινότητες ({pe(100*far.population.sum()/P)}%) ζουν 10+ χλμ. σε ευθεία γραμμή από τον πλησιέστερο. Μεγαλύτερες: {names(far_top, 'name_el')}. Η ευθύγραμμη απόσταση υποεκτιμά τον χρόνο μετάβασης· μόνο το οδικό δίκτυο μπορεί να δείξει τον πραγματικό.",
    f"<b>Η πρόσβαση σε νοσοκομείο είναι το αθέατο κενό.</b> {fe(fh.population.sum())} κάτοικοι σε {len(fh)} κοινότητες ζουν 30+ χλμ. από δημόσιο νοσοκομείο με ΤΑΕΠ. Μεγαλύτερες: {names(fh_top, 'name_el')}.",
    f"<b>Η σεισμική απειλή είναι κυρίως στη θάλασσα.</b> Το {off:.0f}% των {len(q4)} σεισμών ≥ 4 από το 2000 έγινε στη θάλασσα. {fe(seis_top.population.sum())} κάτοικοι ζουν στο τεταρτημόριο των κοινοτήτων με τους περισσότερους σεισμούς ≥ 3 σε ακτίνα 30 χλμ.",
]
html = open(TPL).read()
html = (html.replace("__DATA__", json.dumps(d, ensure_ascii=False, separators=(",", ":")))
        .replace("__INSIGHTS_EN__", "".join(f"<li>{i}</li>" for i in en)).replace("__INSIGHTS_EL__", "".join(f"<li>{i}</li>" for i in el))
        .replace("__FIRE_LAST__", d["meta"]["fire_last"]).replace("__EQ_LAST__", d["meta"]["eq_last"]).replace("__BUILT__", d["meta"]["built"])
        .replace("__COMPANY__", COMPANY))
open(OUT, "w").write(html)
strip = lambda x: x.replace("<b>", "").replace("</b>", "").replace("&amp;", "&")
open(f"{O}/insights.txt", "w").write("\n".join(map(strip, en)) + "\n\n" + "\n".join(map(strip, el)))
print("\n".join(map(strip, en)))

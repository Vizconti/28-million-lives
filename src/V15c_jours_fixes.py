#!/usr/bin/env python3
"""V15c. Is the birthday the ONLY day with extra deaths?

For each of the 365 calendar days, compute observed deaths vs expected (local 2-week neighbourhood
average, excluding the day itself and ±3 days to avoid leakage from narrow anomalies). The ratio
shows which fixed dates have excess mortality (New Year, Christmas, All Saints, Bastille Day…).
We compare that to the birthday effect (+6% on one's own anniversary, averaged over the
population), which is NOT visible here by construction: every birthday is a different calendar day,
so the effect dilutes to 1/365 across the year.

Scope: France, 1972-2025 (early 1970-1971 coverage is incomplete), all ages, complete dates.

  py -3.12 src/V15c_jours_fixes.py
Output: sorties/V15c_jours_fixes/ (CSV + special_dates_calendar.html, in English for sharing)
"""
import os

from commun import config, chemin, connexion, sql_path, exiger, Chrono

SPECIAL = [
    ("Jan 1", 1, 1, "New Year's Day"),
    ("Jan 6", 1, 6, "Epiphany"),
    ("Feb 2", 2, 2, "Candlemas"),
    ("Feb 14", 2, 14, "Valentine's Day"),
    ("Mar 8", 3, 8, "Women's Day"),
    ("Apr 1", 4, 1, "April Fools'"),
    ("May 1", 5, 1, "Labor Day"),
    ("May 8", 5, 8, "Victory in Europe Day"),
    ("Jul 14", 7, 14, "Bastille Day"),
    ("Aug 15", 8, 15, "Assumption"),
    ("Nov 1", 11, 1, "All Saints' Day"),
    ("Nov 11", 11, 11, "Armistice Day"),
    ("Nov 25", 11, 25, "Thanksgiving-like"),
    ("Dec 24", 12, 24, "Christmas Eve"),
    ("Dec 25", 12, 25, "Christmas Day"),
    ("Dec 31", 12, 31, "New Year's Eve"),
]


def main():
    cfg = config()
    src = os.path.join(cfg["chemins"]["base"], "deces.parquet")
    exiger(src, "src/10_ingestion.py")
    out = chemin(cfg, "sorties", "V15c_jours_fixes")
    con = connexion(cfg)
    ch = Chrono("V15c : special calendar dates")

    df = con.execute(f"""
        WITH d AS (SELECT date_deces dd, month(date_deces) m, day(date_deces) j
                   FROM read_parquet('{sql_path(src)}')
                   WHERE date_deces IS NOT NULL
                     AND year(date_deces) BETWEEN 1972 AND 2025
                     AND NOT (month(date_deces) = 2 AND day(date_deces) = 29)),
             per_day AS (SELECT m, j, count(*) n FROM d GROUP BY 1, 2),
             doy_of AS (
                SELECT m, j,
                       date_diff('day', make_date(2001, 1, 1), make_date(2001, m, j)) + 1 AS doy
                FROM per_day),
             pd AS (SELECT p.m, p.j, d.doy, p.n FROM per_day p JOIN doy_of d USING (m, j))
        SELECT a.doy, a.m, a.j, a.n AS obs,
               -- expected = mean of daily counts in the ±14-day window, excluding ±3 days around the target
               (SELECT avg(b.n) FROM pd b
                 WHERE ((abs(b.doy - a.doy) BETWEEN 4 AND 14)
                        OR (abs(b.doy - a.doy + 365) BETWEEN 4 AND 14)
                        OR (abs(b.doy - a.doy - 365) BETWEEN 4 AND 14))) AS expected
        FROM pd a ORDER BY a.doy""").df()

    df["ratio"] = df.obs / df.expected
    df["excess_pct"] = (100 * (df.ratio - 1)).round(2)
    # Poisson approximation: Var(obs) ≈ obs, Var(expected) ≈ expected / 22
    # (expected is a mean of ~22 neighbour days). Delta-method SE on the ratio:
    from numpy import sqrt as _sqrt
    df["se_pct"] = (100 * _sqrt(1 / df.obs + 1 / (22 * df.expected))).round(3)
    df["z"] = (df.obs - df.expected) / _sqrt(df.expected)
    df["sig95"] = df.z.abs() >= 1.96      # p<0.05 two-sided
    df["sig999"] = df.z.abs() >= 3.29     # p<0.001
    df.to_csv(os.path.join(out, "V15c_days_of_year.csv"), index=False)

    # Known dates summary
    import pandas as pd
    hits = []
    for lbl, m, j, desc in SPECIAL:
        row = df[(df.m == m) & (df.j == j)]
        if len(row):
            r = row.iloc[0]
            hits.append(dict(date=lbl, name=desc, deaths=int(r.obs), expected=round(r.expected, 1),
                             ratio=round(r.ratio, 4), excess_pct=round((r.ratio - 1) * 100, 2)))
    hits_df = pd.DataFrame(hits).sort_values("excess_pct", ascending=False)
    hits_df.to_csv(os.path.join(out, "V15c_fixed_dates.csv"), index=False)
    print("\nFixed-date deaths vs expected (observed / local average):")
    print(hits_df.to_string(index=False))

    top = df.sort_values("ratio", ascending=False).head(10)
    bot = df.sort_values("ratio").head(10)
    print("\nTop 10 days above expected:")
    print(top[["m", "j", "obs", "expected", "excess_pct"]].to_string(index=False))
    print("\nTop 10 days below expected:")
    print(bot[["m", "j", "obs", "expected", "excess_pct"]].to_string(index=False))

    graphe(df, hits, os.path.join(out, "special_dates_calendar.html"))
    ch.fin()


def graphe(df, hits, path):
    import plotly.graph_objects as go
    GRAY, BLUE, ORANGE, TXT, TXT2 = "#c3c3c3", "#257de0", "#f47230", "#191919", "#666"

    df = df.sort_values("doy")
    # month ticks
    first = [1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335]
    labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    fig = go.Figure()
    excess = 100 * (df.ratio - 1)
    # 95 % confidence band around 0 (no excess) : ± 1.96 * SE per day
    band = 1.96 * df.se_pct.values
    fig.add_trace(go.Scatter(
        x=df.doy, y=band, mode="lines", line=dict(width=0),
        showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(
        x=df.doy, y=-band, mode="lines", fill="tonexty", fillcolor="rgba(140,140,140,0.65)",
        line=dict(width=0), name="95 % confidence band (no excess)",
        hovertemplate="±%{y:.2f}% (95 % CI)<extra></extra>"))
    # bars : coloured by significance
    def colour(row):
        if row.sig999:
            return "#c23366" if row.excess_pct > 0 else "#3d6cc0"
        if row.sig95:
            return "#d88a3b" if row.excess_pct > 0 else "#6aa0d6"
        return GRAY
    bar_colours = df.apply(colour, axis=1).tolist()
    fig.add_trace(go.Bar(
        x=df.doy, y=excess, marker_color=bar_colours, marker_line_width=0,
        customdata=df[["m", "j", "obs", "expected", "se_pct", "z"]],
        hovertemplate="%{customdata[0]:d}/%{customdata[1]:d}<br>"
                      "<b>%{y:+.1f} %</b> vs expected (±%{customdata[4]:.2f} %, 95 %)<br>"
                      "%{customdata[2]:,} deaths observed, %{customdata[3]:,.0f} expected<br>"
                      "z = %{customdata[5]:.2f}"
                      "<extra></extra>",
        name="Daily excess"))
    # annotations for hits
    hits_sorted = sorted(hits, key=lambda h: h["excess_pct"], reverse=True)
    for h in hits_sorted:
        doy = df[(df.m.isin([int(h["date"].split()[0] == "Jan") or 0])) & 1].doy  # placeholder
    # simpler: compute doy directly
    import datetime as dt
    for h in hits:
        m_name, d_num = h["date"].split()
        month = dt.datetime.strptime(m_name, "%b").month
        day = int(d_num)
        doy = (dt.date(2001, month, day) - dt.date(2001, 1, 1)).days + 1
        colour = "#c33" if h["excess_pct"] >= 5 else ("#c80" if h["excess_pct"] >= 1.5 else ("#48c" if h["excess_pct"] <= -1.5 else TXT2))
        fig.add_annotation(x=doy, y=h["excess_pct"], text=f"<b>{h['date']}</b><br>{h['excess_pct']:+.1f}%",
                           showarrow=True, arrowhead=0, arrowwidth=0.7, arrowcolor=colour,
                           ax=0, ay=-40 if h["excess_pct"] >= 0 else 40,
                           font=dict(size=10, color=colour))

    # reference line : the birthday effect (+6%)
    fig.add_hline(y=6, line=dict(color=ORANGE, width=1.5, dash="dash"),
                  annotation_text=" Birthday effect (+6%)", annotation_position="top right",
                  annotation=dict(font=dict(color=ORANGE, size=11)))
    fig.add_hline(y=0, line=dict(color=TXT2, width=0.6))

    fig.update_layout(template="simple_white", separators=",.",
        font=dict(family="system-ui, sans-serif", size=13, color=TXT),
        margin=dict(l=60, r=30, t=100, b=50), height=560, bargap=0.1,
        title=dict(text="Does any calendar date carry its own excess mortality?<br>"
                        "<sup style='color:#666'>Daily deaths vs local 2-week baseline, France 1972-2025, all ages. "
                        "The dashed orange line is the <b>birthday effect</b> (+6% on one's own anniversary), invisible "
                        "here because every birthday is a different calendar day. "
                        "Y-axis capped at ±10 % for readability; Dec 31 drops to −35 % (deferred to Jan 1).</sup>"),
        xaxis=dict(title=None, tickvals=first, ticktext=labels, range=[0.5, 365.5]),
        yaxis=dict(title="Excess deaths vs expected (%)", gridcolor="#eeeeee",
                   ticksuffix=" %", zeroline=False, range=[-10, 10], fixedrange=False))

    # HTML wrapper
    tab_rows = "".join(
        f"<tr><td>{h['date']}</td><td>{h['name']}</td><td style='text-align:right'>{h['deaths']:,}</td>"
        f"<td style='text-align:right'>{h['expected']:,.0f}</td>"
        f"<td style='text-align:right;color:{'#c33' if h['excess_pct']>=0 else '#48c'}'><b>{h['excess_pct']:+.1f} %</b></td></tr>"
        for h in sorted(hits, key=lambda h: h["excess_pct"], reverse=True)
    ).replace(",", " ")

    html = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Special calendar dates and death</title>",
            "<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#191919}"
            "p{color:#444;line-height:1.5}table{border-collapse:collapse;margin:16px 0}"
            "th,td{font-size:13px;padding:4px 10px;border-bottom:1px solid #eee}th{text-align:left;color:#666;font-weight:normal}</style></head><body>",
            "<h1>Does any calendar date have its own excess mortality?</h1>",
            "<p>In an earlier post we showed that people are about <b>6 % more likely to die on their own birthday</b> "
            "than on any other day of the year. That is a <i>personal</i> effect: each birthday is a different calendar "
            "day for each person, so if you aggregate deaths by calendar date it dilutes to zero.</p>",
            "<p>Below: 54 years of French death records (1972-2025, ~30 million deaths). "
            "For each of the 365 calendar days we compare the number of deaths to a local 2-week baseline "
            "(±4 to ±14 days, excluding the immediate surroundings). A bar above the zero line means more deaths than "
            "a typical day of that season.</p>",
            "<p>The <b>grey ribbon</b> is the 95 % confidence band around « no excess »: a bar that stays inside is "
            "statistical noise. <b>Orange / blue bars</b> cross the 95 % threshold; <b>red / dark blue</b> cross the "
            "99.9 % threshold (p &lt; 0.001). Only a handful of days leave the ribbon.</p>",
            fig.to_html(full_html=False, include_plotlyjs=True),
            "<h3>Known dates, ranked by excess</h3>",
            f"<table><tr><th>Date</th><th>Name</th><th style='text-align:right'>Deaths</th><th style='text-align:right'>Expected</th><th style='text-align:right'>Excess</th></tr>{tab_rows}</table>",
            "<p style='font-size:12px;color:#666'>Source: INSEE death records 1972-2025. February 29 excluded. "
            "Expected = mean of daily deaths in the ±4 to ±14 day window (local baseline). "
            "Full day-by-day data in V15c_days_of_year.csv.</p>",
            "</body></html>"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"\n-> {path}")


if __name__ == "__main__":
    main()

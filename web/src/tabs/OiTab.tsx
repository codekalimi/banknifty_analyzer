import { marked } from "marked";
import { useEffect, useRef, useState } from "react";
import { type BuildUp, useFindings, useJob, useLive, useLiveDays, useOi } from "../api";
import { BU_COLOR, LiveChart, OiBars, useColors } from "../components/charts";
import { Callout, DataTable, ErrorNote, Expander, JobNote, Loading, Metric, Seg, Tabs } from "../components/ui";
import { recall, remember } from "../storage";
import { dayLabel, dayShort, hhmm, lakh, n0, pctSigned, signed0 } from "../format";

const LABEL: Record<BuildUp, string> = {
  long_build: "Long build-up",
  short_cover: "Short covering",
  short_build: "Short build-up",
  long_unwind: "Long unwinding",
  neutral: "Neutral",
};

function BuildUpLegend() {
  const c = useColors();
  const col = BU_COLOR(c);
  return (
    <div className="row small" style={{ gap: 16, marginTop: 4 }}>
      {(Object.keys(LABEL) as BuildUp[]).map((k) => (
        <span key={k}>
          <span className="dot" style={{ background: col[k] }} />
          {LABEL[k]}
        </span>
      ))}
    </div>
  );
}

const AUTO_EVERY_MS = 5 * 60_000; // Kite candles are 5 minutes: fetching more often adds nothing

function Live() {
  const days = useLiveDays();
  const [day, setDay] = useState<string | undefined>();
  const [win, setWin] = useState(15);
  const [auto, setAuto] = useState(() => recall("bna.liveAuto") === "1");
  const [tick, setTick] = useState(0);
  const job = useJob("live");
  const d = day ?? days.data?.days[0];
  const isToday = d === days.data?.today;
  const live = useLive(d, win, isToday);
  const lastAuto = useRef(0);

  useEffect(() => remember("bna.liveAuto", auto ? "1" : "0"), [auto]);
  useEffect(() => {
    const t = setInterval(() => setTick((x) => x + 1), 30_000);
    return () => clearInterval(t);
  }, []);

  // Auto: while the market is open and this is today's session, fetch when the saved data is 5+ minutes old.
  const fetchedAt = live.data?.fetched_at;
  useEffect(() => {
    if (!auto || !isToday || !days.data?.market_open || job.running) return;
    const age = Date.now() - (fetchedAt ? new Date(fetchedAt).getTime() : 0);
    if (age > AUTO_EVERY_MS && Date.now() - lastAuto.current > AUTO_EVERY_MS) {
      lastAuto.current = Date.now();
      job.run({ day: d, window: win });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick, auto, isToday, days.data?.market_open, job.running, fetchedAt, d, win]);

  const v = live.data;
  return (
    <div>
      <div className="row" style={{ alignItems: "flex-end", gap: 18 }}>
        <div style={{ minWidth: 220 }}>
          <div className="muted small">Session</div>
          <select value={d ?? ""} onChange={(e) => setDay(e.target.value)}>
            {(days.data?.days ?? []).map((x) => (
              <option key={x} value={x}>
                {dayLabel(x)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <div className="muted small">Block</div>
          <Seg options={[[15, "15 min"], [30, "30 min"], [60, "60 min"]]} value={win} onChange={setWin} />
        </div>
        <div style={{ width: 200 }}>
          <button className="btn" disabled={job.running} onClick={() => job.run({ day: d, window: win })}>
            🔄 Refresh from Kite
          </button>
        </div>
        <label className="check small" title="Fetches every 5 minutes while the market is open and this page is open">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          Auto every 5 min (market hours)
        </label>
      </div>
      <div style={{ marginTop: 8 }}>
        <JobNote job={job.job} error={job.error} running="Fetching 5-minute candles with OI from Kite (about 20 s)…" />
      </div>
      {v?.fetched_at ? <p className="caption">Last fetched {dayShort(v.fetched_at)} {hhmm(v.fetched_at)}</p> : null}

      {live.isLoading ? <Loading /> : null}
      {v && !v.available ? (
        <Callout kind="info">
          Nothing fetched for this session yet. In market hours press <b>Refresh from Kite</b> (or turn on <b>Auto</b>).
          Each fetch also saves the day for later study.
        </Callout>
      ) : null}
      {v?.available ? (
        <>
          <div className="grid g5" style={{ gridTemplateColumns: "1.4fr 1.4fr 0.8fr 1.4fr", marginTop: 8 }}>
            {v.so_far ? (
              <Metric label={`Futures so far (${hhmm(v.so_far.as_of)})`} value={v.so_far.label} sub={`price ${pctSigned(v.so_far.price_pct)}, OI ${pctSigned(v.so_far.oi_pct)} (live feed)`} />
            ) : (
              <div />
            )}
            {v.blocks?.length ? (
              (() => {
                const b = v.blocks[v.blocks.length - 1];
                return (
                  <Metric
                    label={`Last block (${hhmm(b.start)})`}
                    value={b.label}
                    sub={`price ${pctSigned(b.price_pct)}, OI ${pctSigned(b.oi_pct)}${b.complete ? "" : ", still open"}`}
                  />
                );
              })()
            ) : (
              <div />
            )}
            {v.agreement ? <Metric label="Banks with the index" value={`${v.agreement[0]} of ${v.agreement[1]}`} sub="today's direction" /> : <div />}
            <Metric
              label="Official (NSE, evening)"
              value={v.official ? v.official.label : "not yet"}
              sub={v.official ? `futures OI ${pctSigned(v.official.fut_oi_pct, 1)}, all months` : "published after the close"}
            />
          </div>
          <div className="section">
            <LiveChart price={v.price ?? []} blocks={v.blocks ?? []} />
            <BuildUpLegend />
            <p className="caption">
              Bars: change in near-month futures OI in each block. Green = price up, orange = price down; dark = new
              positions (build-up), light = positions closing (covering / unwinding). Live-feed OI can differ from the
              official end-of-day figure: read the blocks as the flow within the day.
            </p>
          </div>
          {v.flow?.length && v.so_far ? (
            <div className="grid g2 section">
              <div>
                <div className="chart-title">Option OI added in the last {win} min</div>
                <OiBars rows={v.flow} spot={v.so_far.close} keys={["call_win", "put_win"]} />
              </div>
              <div>
                <div className="chart-title">Option OI added since the previous close</div>
                <OiBars rows={v.flow} spot={v.so_far.close} keys={["call_day", "put_day"]} />
              </div>
            </div>
          ) : null}
          <div className="grid section" style={{ gridTemplateColumns: "minmax(0,3fr) minmax(0,2fr)" }}>
            <div>
              <div className="chart-title">{win}-minute blocks</div>
              <DataTable
                maxHeight={380}
                rows={[...(v.blocks ?? [])].reverse()}
                columns={[
                  { key: "b", label: "Block", render: (r) => hhmm(r.start) + (r.complete ? "" : " …") },
                  { key: "c", label: "Close", right: true, render: (r) => n0(r.close) },
                  { key: "p", label: "Price %", right: true, render: (r) => pctSigned(r.price_pct) },
                  { key: "o", label: "OI change", right: true, render: (r) => signed0(r.oi_change) },
                  { key: "u", label: "Build-up", render: (r) => r.label },
                ]}
              />
            </div>
            <div>
              <div className="chart-title">Bank futures</div>
              <DataTable
                rows={v.banks ?? []}
                columns={[
                  { key: "n", label: "Name", render: (r) => (r.is_index ? <b>{r.name}</b> : r.name) },
                  { key: "p", label: "Today", right: true, render: (r) => pctSigned(r.price_pct) },
                  { key: "t", label: "Build-up today", render: (r) => r.label },
                  { key: "w", label: `Last ${win} min`, render: (r) => r.win_label },
                ]}
              />
            </div>
          </div>
          <p className="caption">
            Not tested as a predictor yet: Kite keeps no intraday OI for expired contracts, so there is no past to test on.
            Every fetch saves the day; after a few months we can measure it like the end-of-day study.
          </p>
        </>
      ) : null}
    </div>
  );
}

function EndOfDay({ day }: { day: string }) {
  const q = useOi(day);
  const f = useFindings();
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorNote error={q.error} />;
  const r = q.data!;
  if (!r.available)
    return (
      <Callout kind="info">
        No open-interest data for this day yet. Press <b>2 · Update data</b> (it also reads NSE's daily F&O file, published
        in the evening).
      </Callout>
    );
  return (
    <div>
      <p className="caption">
        From NSE's end-of-day F&O file. Options of the {dayShort(r.expiry)} expiry ({r.days_to_expiry} days), the nearest
        one still alive tomorrow. OI is in lakh units (contracts × lot size).
      </p>
      <div className="grid g5" style={{ gridTemplateColumns: "1.5fr 1fr 1fr 1fr 1fr" }}>
        <Metric label="Futures build-up" value={r.build_up_label} sub={r.price_pct != null ? `price ${pctSigned(r.price_pct)}, futures OI ${pctSigned(r.fut_oi_pct, 1)}` : ""} />
        <Metric label="Call wall" value={n0(r.call_wall?.strike)} sub={`most call OI above · ${lakh(r.call_wall?.value)}`} />
        <Metric label="Put wall" value={n0(r.put_wall?.strike)} sub={`most put OI below · ${lakh(r.put_wall?.value)}`} />
        <Metric
          label="PCR"
          value={r.pcr?.toFixed(2) ?? "–"}
          delta={r.pcr_z != null ? `z ${r.pcr_z > 0 ? "+" : ""}${r.pcr_z.toFixed(1)} vs 60 days` : null}
          sub="put OI / call OI"
        />
        <Metric label="Max pain" value={n0(r.max_pain)} sub="least value to option buyers" />
      </div>
      <p style={{ marginTop: 12 }}>
        <b>{r.build_up_label}:</b> {r.meaning}
      </p>
      {r.high_pcr_up_day ? (
        <Callout kind="good">
          📐 <b>High PCR on an up day</b> (z {r.pcr_z! > 0 ? "+" : ""}
          {r.pcr_z!.toFixed(1)}). In 2016–2026 the next day was up about 60% of the time (other up days 52%), average
          +0.25%. A small lean for tomorrow, not a signal.
        </Callout>
      ) : null}
      <div className="grid g2 section">
        <div>
          <div className="chart-title">Open interest by strike</div>
          <OiBars rows={r.chain ?? []} spot={r.spot!} keys={["call_oi", "put_oi"]} />
        </div>
        <div>
          <div className="chart-title">Change in OI today</div>
          <OiBars rows={r.chain ?? []} spot={r.spot!} keys={["call_chg", "put_chg"]} />
        </div>
      </div>
      <p className="caption">
        Big call OI above the price = call writers who want it to stay below. Big put OI below = put writers who want it
        to stay above. Big OI on the wrong side (calls below, puts above) = writers who are losing and may have to cover.
      </p>
      <div className="section">
        <h3>Last days</h3>
        <DataTable
          rows={r.history ?? []}
          columns={[
            { key: "d", label: "Day", render: (x) => dayShort(x.day) },
            { key: "c", label: "Close", right: true, render: (x) => n0(x.spot) },
            { key: "p", label: "Change %", right: true, render: (x) => pctSigned(x.price_pct) },
            { key: "o", label: "Futures OI %", right: true, render: (x) => pctSigned(x.fut_oi_pct, 1) },
            { key: "b", label: "Build-up", render: (x) => (x.build_up ? LABEL[x.build_up] : "–") },
            { key: "pw", label: "Put wall", right: true, render: (x) => n0(x.put_wall) },
            { key: "cw", label: "Call wall", right: true, render: (x) => n0(x.call_wall) },
            { key: "pcr", label: "PCR", right: true, render: (x) => x.pcr?.toFixed(2) ?? "–" },
            { key: "z", label: "PCR z", right: true, render: (x) => (x.pcr_z == null ? "–" : `${x.pcr_z > 0 ? "+" : ""}${x.pcr_z.toFixed(1)}`) },
            { key: "mp", label: "Max pain", right: true, render: (x) => n0(x.max_pain) },
          ]}
        />
      </div>
      <Callout kind="warn">🔬 {r.verdict}</Callout>
      {f.data?.markdown ? (
        <Expander title="The full study (11 years of NSE data)">
          <div className="md" dangerouslySetInnerHTML={{ __html: marked.parse(f.data.markdown, { async: false }) as string }} />
        </Expander>
      ) : null}
    </div>
  );
}

export function OiTab({ day }: { day: string }) {
  const [sub, setSub] = useState<"live" | "eod">(() => (recall("bna.oiSub") === "eod" ? "eod" : "live"));
  useEffect(() => remember("bna.oiSub", sub), [sub]);
  return (
    <div>
      <Tabs
        sub
        tabs={[
          ["live", "⚡ Live today (Kite)"],
          ["eod", "🌙 End of day (NSE)"],
        ]}
        value={sub}
        onChange={setSub}
      />
      {sub === "live" ? <Live /> : <EndOfDay day={day} />}
    </div>
  );
}

import { marked } from "marked";
import { useEffect, useRef, useState } from "react";
import { type BuildUp, type LiveView, useFindings, useJob, useLive, useLiveDays, useOi } from "../api";
import { BU_COLOR, LiveChart, OiBars, useColors } from "../components/charts";
import { Callout, DataTable, ErrorNote, Expander, JobNote, Loading, Metric, Panel, Seg, Signed, Strip, Tabs } from "../components/ui";
import { recall, remember } from "../storage";
import { dayLabel, dayShort, hhmm, lakh, n0, pctSigned, signed0 } from "../format";

const LABEL: Record<BuildUp, string> = {
  long_build: "Long build-up",
  short_cover: "Short covering",
  short_build: "Short build-up",
  long_unwind: "Long unwinding",
  neutral: "Neutral",
};

/** A build-up name with its colour square, used in tables and metrics. */
function Bu({ k, text }: { k: BuildUp | null | undefined; text?: string }) {
  const col = BU_COLOR(useColors());
  if (!k) return <span className="muted">–</span>;
  return (
    <span style={{ whiteSpace: "nowrap" }}>
      <span className="dot" style={{ background: col[k] }} />
      {text ?? LABEL[k]}
    </span>
  );
}

function BuildUpLegend() {
  return (
    <div className="row small muted" style={{ gap: 14 }}>
      {(Object.keys(LABEL) as BuildUp[]).map((k) => (
        <Bu key={k} k={k} />
      ))}
    </div>
  );
}

const AUTO_EVERY_MS = 5 * 60_000; // Kite candles are 5 minutes: fetching more often adds nothing

// What each build-up says about who is acting, in plain words.
const MEANS: Record<BuildUp, string> = {
  long_build: "price up with new positions: buyers are adding fresh longs, so the move has fuel",
  short_cover: "price up while positions close: sellers are exiting (short covering). Covering rallies often fade once the covering is done",
  short_build: "price down with new positions: sellers are adding fresh shorts, so the fall has fuel",
  long_unwind: "price down while positions close: buyers are exiting (long unwinding). Weak, but no new sellers yet; these falls often slow once the exits are done",
  neutral: "price and OI barely moved: no clear side is acting",
};
const SIDE: Record<BuildUp, "up" | "down" | null> = {
  long_build: "up",
  short_cover: "up",
  short_build: "down",
  long_unwind: "down",
  neutral: null,
};
const FRESH = (b: BuildUp) => b === "long_build" || b === "short_build";

/** A short reading of the live numbers: who is acting, whether it is broad, and what to watch. */
function liveReading(v: LiveView): { points: string[]; lean: string; kind: "good" | "bad" | "info" } {
  const pts: string[] = [];
  const s = v.so_far;
  if (!s) return { points: [], lean: "", kind: "info" };
  pts.push(`So far today: ${s.label.toLowerCase()}, ${MEANS[s.build_up]}.`);

  const blocks = v.blocks ?? [];
  const last = blocks.at(-1);
  if (last) {
    const recent = blocks.slice(-3).map((b) => b.build_up);
    const sameSide = SIDE[last.build_up] === SIDE[s.build_up];
    if (last.build_up === "neutral") pts.push(`The last block (${hhmm(last.start)}) is quiet: the flow has paused.`);
    else if (sameSide)
      pts.push(
        `The last block (${hhmm(last.start)}) agrees: ${last.label.toLowerCase()}${
          recent.every((b) => SIDE[b] === SIDE[s.build_up]) ? ", and so do the last 3 blocks" : ""
        }.`,
      );
    else pts.push(`The last block (${hhmm(last.start)}) turned to ${last.label.toLowerCase()}: the day's side is losing grip. Watch the next block.`);
  }

  if (v.agreement) {
    const [n, of] = v.agreement;
    if (n >= of - 1) pts.push(`${n} of ${of} big banks move with the index: a broad move, more reliable.`);
    else if (n <= of / 2) pts.push(`Only ${n} of ${of} big banks move with the index: a narrow move, less reliable.`);
    else pts.push(`${n} of ${of} big banks move with the index: mixed support.`);
  }

  const flow = v.flow ?? [];
  if (flow.length) {
    const calls = flow.reduce((a, r) => a + (r.call_day ?? 0), 0);
    const puts = flow.reduce((a, r) => a + (r.put_day ?? 0), 0);
    if (puts > 0 && puts > calls * 1.3)
      pts.push("Option writers added more puts than calls: they are betting the price stays above (support below).");
    else if (calls > 0 && calls > puts * 1.3)
      pts.push("Option writers added more calls than puts: they are betting the price stays below (resistance above).");
  }

  if (v.official && v.official.build_up !== s.build_up)
    pts.push(
      `NSE's official evening figure (all months) says ${v.official.label.toLowerCase()}, OI ${pctSigned(v.official.fut_oi_pct, 1)}. ` +
        (SIDE[v.official.build_up] === SIDE[s.build_up]
          ? `Same direction, but ${FRESH(v.official.build_up) ? "with new positions" : "mostly from positions closing"}: ${
              FRESH(v.official.build_up) ? "the move is better backed than the live feed showed" : "the move had less fresh money behind it than the live feed showed"
            }.`
          : "It disagrees with the live feed: trust the official figure for tomorrow."),
    );

  const side = SIDE[s.build_up];
  const offFresh = v.official ? FRESH(v.official.build_up) : FRESH(s.build_up);
  const broad = v.agreement ? v.agreement[0] >= v.agreement[1] - 1 : false;
  let lean: string;
  if (!side) lean = "No side in control. Wait for a block with clear build-up.";
  else {
    const who = side === "up" ? "Buyers" : "Sellers";
    const strength = offFresh && broad ? "strongly" : offFresh || broad ? "mostly" : "weakly";
    lean = `${who} are ${strength} in control.${
      !offFresh ? ` The move came more from the other side exiting than from new ${side === "up" ? "buying" : "selling"}, so follow-through is less sure.` : ""
    }`;
  }
  return { points: pts, lean, kind: side === "up" ? "good" : side === "down" ? "bad" : "info" };
}

function LiveReading({ v }: { v: LiveView }) {
  const r = liveReading(v);
  if (!r.points.length) return null;
  return (
    <Panel title="What the market is saying" right={<span className="small muted">a reading, not a tested signal</span>}>
      <ul style={{ margin: 0 }}>
        {r.points.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      <Callout kind={r.kind} title="In short:">
        {r.lean}
      </Callout>
    </Panel>
  );
}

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
  const last = v?.blocks?.length ? v.blocks[v.blocks.length - 1] : null;
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="row" style={{ gap: 14 }}>
        <label className="row small" style={{ gap: 6 }}>
          <span className="label-caps">Session</span>
          <select value={d ?? ""} onChange={(e) => setDay(e.target.value)}>
            {(days.data?.days ?? []).map((x) => (
              <option key={x} value={x}>
                {dayLabel(x)}
              </option>
            ))}
          </select>
        </label>
        <div className="row small" style={{ gap: 6 }}>
          <span className="label-caps">Block</span>
          <Seg options={[[15, "15m"], [30, "30m"], [60, "60m"]]} value={win} onChange={setWin} />
        </div>
        <button className="btn" disabled={job.running} onClick={() => job.run({ day: d, window: win })}>
          Refresh from Kite
        </button>
        <label className="check small" title="Fetches every 5 minutes while the market is open and this page is open">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          Auto every 5 min
        </label>
        {auto && isToday && days.data?.market_open ? <span className="led up" title="Auto refresh is on" /> : null}
        {v?.fetched_at ? (
          <span className="small muted mono" style={{ marginLeft: "auto" }}>
            fetched {dayShort(v.fetched_at)} {hhmm(v.fetched_at)}
          </span>
        ) : null}
      </div>
      <JobNote job={job.job} error={job.error} running="Fetching 5-minute candles with OI from Kite (about 20 s)…" />

      {live.isLoading ? <Loading /> : null}
      {v && !v.available ? (
        <Panel>
          <div className="empty">
            Nothing fetched for this session yet. In market hours press <b>Refresh from Kite</b> (or turn on <b>Auto</b>).
            Each fetch also saves the day for later study.
          </div>
        </Panel>
      ) : null}
      {v?.available ? (
        <>
          <Strip>
            {v.so_far ? (
              <Metric
                text
                label={`Futures so far · ${hhmm(v.so_far.as_of)}`}
                value={<Bu k={v.so_far.build_up} text={v.so_far.label} />}
                sub={`price ${pctSigned(v.so_far.price_pct)} · OI ${pctSigned(v.so_far.oi_pct)}`}
              />
            ) : (
              <div />
            )}
            {last ? (
              <Metric
                text
                label={`Last block · ${hhmm(last.start)}${last.complete ? "" : " (open)"}`}
                value={<Bu k={last.build_up} text={last.label} />}
                sub={`price ${pctSigned(last.price_pct)} · OI ${pctSigned(last.oi_pct)}`}
              />
            ) : (
              <div />
            )}
            {v.agreement ? (
              <Metric label="Banks with index" value={`${v.agreement[0]}/${v.agreement[1]}`} sub="today's direction" />
            ) : (
              <div />
            )}
            <Metric
              text
              label="Official · NSE evening"
              value={v.official ? <Bu k={v.official.build_up} text={v.official.label} /> : <span className="muted">not yet</span>}
              sub={v.official ? `futures OI ${pctSigned(v.official.fut_oi_pct, 1)}, all months` : "published after the close"}
            />
          </Strip>
          <LiveReading v={v} />
          <Panel title="Near-month futures · price and OI change per block" right={<BuildUpLegend />}>
            <LiveChart price={v.price ?? []} blocks={v.blocks ?? []} />
            <p className="caption">
              Bright = new positions (build-up), faded = positions closing (covering / unwinding). Live-feed OI can differ
              from the official end-of-day figure: read the blocks as the flow within the day.
            </p>
          </Panel>
          {v.flow?.length && v.so_far ? (
            <div className="grid g2">
              <Panel title={`Option OI added · last ${win} min`}>
                <OiBars rows={v.flow} spot={v.so_far.close} keys={["call_win", "put_win"]} />
              </Panel>
              <Panel title="Option OI added · since previous close">
                <OiBars rows={v.flow} spot={v.so_far.close} keys={["call_day", "put_day"]} />
              </Panel>
            </div>
          ) : null}
          <div className="grid g-plan">
            <Panel title={`${win}-minute blocks`} flush>
              <DataTable
                maxHeight={380}
                rows={[...(v.blocks ?? [])].reverse()}
                columns={[
                  { key: "b", label: "Block", render: (r) => <span className="mono">{hhmm(r.start) + (r.complete ? "" : " …")}</span> },
                  { key: "c", label: "Close", right: true, render: (r) => n0(r.close) },
                  { key: "p", label: "Price %", right: true, render: (r) => <Signed value={r.price_pct} text={pctSigned(r.price_pct)} /> },
                  { key: "o", label: "OI chg", right: true, render: (r) => <Signed value={r.oi_change} text={signed0(r.oi_change)} /> },
                  { key: "u", label: "Build-up", render: (r) => <Bu k={r.build_up} text={r.label} /> },
                ]}
              />
            </Panel>
            <Panel title="Bank futures" flush>
              <DataTable
                rows={v.banks ?? []}
                columns={[
                  { key: "n", label: "Name", render: (r) => (r.is_index ? <b>{r.name}</b> : r.name) },
                  { key: "p", label: "Today", right: true, render: (r) => <Signed value={r.price_pct} text={pctSigned(r.price_pct)} /> },
                  { key: "t", label: "Build-up today", render: (r) => <Bu k={r.build_up} text={r.label} /> },
                  { key: "w", label: `Last ${win}m`, render: (r) => <Bu k={r.win_build_up} text={r.win_label} /> },
                ]}
              />
            </Panel>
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
      <Panel>
        <div className="empty">
          No open-interest data for this day yet. Press <b>Update data</b> (it also reads NSE's daily F&O file, published in
          the evening).
        </div>
      </Panel>
    );
  const z = r.pcr_z;
  return (
    <div className="stack" style={{ gap: 12 }}>
      <p className="caption" style={{ margin: 0 }}>
        NSE end-of-day F&O file · options of the <span className="mono">{dayShort(r.expiry)}</span> expiry (
        {r.days_to_expiry} days), the nearest one still alive tomorrow · OI in lakh units (contracts × lot size)
      </p>
      <Strip cols="1.5fr 1fr 1fr 1fr 1fr">
        <Metric
          text
          label="Futures build-up"
          value={<Bu k={r.build_up} text={r.build_up_label} />}
          sub={r.price_pct != null ? `price ${pctSigned(r.price_pct)} · fut OI ${pctSigned(r.fut_oi_pct, 1)}` : ""}
        />
        <Metric label="Call wall" value={n0(r.call_wall?.strike)} sub={`most call OI above · ${lakh(r.call_wall?.value)}`} />
        <Metric label="Put wall" value={n0(r.put_wall?.strike)} sub={`most put OI below · ${lakh(r.put_wall?.value)}`} />
        <Metric
          label="PCR"
          value={r.pcr?.toFixed(2) ?? "–"}
          delta={z != null ? `z ${z > 0 ? "+" : ""}${z.toFixed(1)}` : null}
          tone={z != null && z >= 0.9 ? "up" : "flat"}
          sub="vs 60 days"
        />
        <Metric label="Max pain" value={n0(r.max_pain)} sub="least value to option buyers" />
      </Strip>
      <Callout kind="info" title={`${r.build_up_label}:`}>
        {r.meaning}
      </Callout>
      {r.high_pcr_up_day ? (
        <Callout kind="good" title={`High PCR on an up day (z ${z! > 0 ? "+" : ""}${z!.toFixed(1)}).`}>
          In 2016–2026 the next day was up about 60% of the time (other up days 52%), average +0.25%. A small lean for
          tomorrow, not a signal.
        </Callout>
      ) : null}
      <div className="grid g2">
        <Panel title="Open interest by strike">
          <OiBars rows={r.chain ?? []} spot={r.spot!} keys={["call_oi", "put_oi"]} />
        </Panel>
        <Panel title="Change in OI today">
          <OiBars rows={r.chain ?? []} spot={r.spot!} keys={["call_chg", "put_chg"]} />
        </Panel>
      </div>
      <p className="caption" style={{ margin: 0 }}>
        Big call OI above the price = call writers who want it to stay below. Big put OI below = put writers who want it to
        stay above. Big OI on the wrong side = writers who are losing and may have to cover.
      </p>
      <Panel title="Last days" flush>
        <DataTable
          rows={r.history ?? []}
          columns={[
            { key: "d", label: "Day", render: (x) => <span className="mono">{dayShort(x.day)}</span> },
            { key: "c", label: "Close", right: true, render: (x) => n0(x.spot) },
            { key: "p", label: "Chg %", right: true, render: (x) => <Signed value={x.price_pct} text={pctSigned(x.price_pct)} /> },
            { key: "o", label: "Fut OI %", right: true, render: (x) => <Signed value={x.fut_oi_pct} text={pctSigned(x.fut_oi_pct, 1)} /> },
            { key: "b", label: "Build-up", render: (x) => <Bu k={x.build_up} /> },
            { key: "pw", label: "Put wall", right: true, render: (x) => n0(x.put_wall) },
            { key: "cw", label: "Call wall", right: true, render: (x) => n0(x.call_wall) },
            { key: "pcr", label: "PCR", right: true, render: (x) => x.pcr?.toFixed(2) ?? "–" },
            { key: "z", label: "PCR z", right: true, render: (x) => (x.pcr_z == null ? "–" : `${x.pcr_z > 0 ? "+" : ""}${x.pcr_z.toFixed(1)}`) },
            { key: "mp", label: "Max pain", right: true, render: (x) => n0(x.max_pain) },
          ]}
        />
      </Panel>
      <Callout kind="warn" title="What the study found:">
        {r.verdict}
      </Callout>
      {f.data?.markdown ? (
        <div className="expanders">
          <Expander title="The full study (11 years of NSE data)">
            <div className="md" dangerouslySetInnerHTML={{ __html: marked.parse(f.data.markdown, { async: false }) as string }} />
          </Expander>
        </div>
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
        tabs={[
          ["live", "Live today · Kite"],
          ["eod", "End of day · NSE"],
        ]}
        value={sub}
        onChange={setSub}
      />
      {sub === "live" ? <Live /> : <EndOfDay day={day} />}
    </div>
  );
}

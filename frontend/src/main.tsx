import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  ChevronRight,
  Clock3,
  Droplet,
  Eye,
  EyeOff,
  FileText,
  FlaskConical,
  History,
  LayoutDashboard,
  LogOut,
  Radio,
  RefreshCw,
  Thermometer,
  Waves,
} from "lucide-react";
import { api, parameters, reportPdf, restore, setSession, stamp, subscribe } from "./api";
import type { Dashboard, Parameter, Reading, Session, Summary } from "./api";
import "./style.css";

const meta = {
  tds: ["Dissolved solids", "mg/L"],
  turbidity: ["Turbidity", "NTU"],
  temperature: ["Temperature", "°C"],
};
const icons = {
  tds: FlaskConical,
  turbidity: Waves,
  temperature: Thermometer,
};
const message = (e: unknown) =>
  e instanceof Error ? e.message : "Connection unavailable";
function Brand() {
  return (
    <div className="brand">
      <span className="mark">
        <Waves size={23} />
      </span>
      Current<span className="branddot">.</span>
    </div>
  );
}
function WaterArt() {
  const ref = React.useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!,
      paint = () => {
        const w = canvas.clientWidth,
          h = canvas.clientHeight,
          d = Math.min(window.devicePixelRatio, 2);
        canvas.width = w * d;
        canvas.height = h * d;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        ctx.scale(d, d);
        for (let band = 0; band < 94; band++) {
          ctx.beginPath();
          for (let x = -2; x <= w + 2; x += 2) {
            const t = x / w,
              depth = band / 94;
            const y =
              h * (0.42 + depth * 0.6) +
              h * (0.1 + depth * 0.13) * Math.sin(t * 7 + depth * 2.4) +
              h * 0.06 * Math.sin(t * 13 - depth * 3);
            if (x === -2) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          }
          ctx.strokeStyle =
            "rgba(145,227,184," +
            (0.13 + 0.38 * Math.pow(Math.sin(band * 0.055), 2)) +
            ")";
          ctx.lineWidth = 0.9;
          ctx.stroke();
        }
      };
    const observer = new ResizeObserver(paint);
    observer.observe(canvas);
    paint();
    return () => observer.disconnect();
  }, []);
  return <canvas ref={ref} aria-hidden="true" className="art" />;
}
function Login() {
  const [enroll, setEnroll] = useState(false),
    [visible, show] = useState(false),
    [busy, working] = useState(false),
    [error, fail] = useState("");
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    fail("");
    working(true);
    const form = new FormData(e.currentTarget),
      data = {
        email: form.get("email"),
        password: form.get("password"),
        remember: form.has("remember"),
        invitation: form.get("invitation"),
      };
    try {
      if (enroll) await api("/auth/enroll", "POST", data);
      setSession(await api<Session>("/auth/login", "POST", data));
    } catch (err) {
      fail(message(err));
    } finally {
      working(false);
    }
  }
  return (
    <main className="login">
      <section className="cover">
        <WaterArt />
        <Brand />
        <div className="cover-copy">
          <span className="cover-icon">
            <Activity />
          </span>
          <h1>
            Water quality
            <br />
            monitoring.
          </h1>
          <p>
            Sensor readings and their assessments,
            <br />
            together in one workspace.
          </p>
        </div>
        <div className="cover-foot">
          <Waves size={17} /> Current monitoring system
        </div>
      </section>
      <section className="entry">
        <div className="entry-box">
          <span className="entry-icon">
            <Droplet />
          </span>
          <h2>{enroll ? "Accept your invitation" : "Welcome back"}</h2>
          <p>
            {enroll
              ? "Create your monitoring account."
              : "Sign in to your monitoring workspace."}
          </p>
          <form onSubmit={submit}>
            <label>
              Email address
              <input
                name="email"
                type="email"
                placeholder="you@example.com"
                autoComplete="email"
                required
              />
            </label>
            <label>
              Password
              <div className="pass">
                <input
                  name="password"
                  type={visible ? "text" : "password"}
                  minLength={enroll ? 12 : 1}
                  maxLength={256}
                  placeholder={
                    enroll ? "At least 12 characters" : "Enter your password"
                  }
                  autoComplete={enroll ? "new-password" : "current-password"}
                  required
                />
                <button
                  type="button"
                  aria-label={visible ? "Hide password" : "Show password"}
                  onClick={() => show(!visible)}
                >
                  {visible ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </label>
            {enroll && (
              <label>
                Invitation code
                <input name="invitation" required />
              </label>
            )}
            <label className="check">
              <input type="checkbox" name="remember" /> Remember me
            </label>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            <button className="primary wide" disabled={busy}>
              {busy ? "Connecting…" : enroll ? "Create account" : "Sign in"}
              <ArrowRight size={17} />
            </button>
          </form>
          <button
            className="textbtn"
            onClick={() => {
              setEnroll(!enroll);
              fail("");
            }}
          >
            {enroll
              ? "Back to sign in"
              : "Have an invitation? Activate account"}
          </button>
        </div>
      </section>
    </main>
  );
}
function PdfAnalysis({ id }: { id: string }) {
  const [pdf, setPdf] = useState<Blob | null>(null);
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (!pdf || !dialog.current) return;
    const objectUrl = URL.createObjectURL(pdf);
    setUrl(objectUrl);
    dialog.current.showModal();
    return () => URL.revokeObjectURL(objectUrl);
  }, [pdf]);

  async function open() {
    setLoading(true);
    setError("");
    try {
      setPdf(await reportPdf(id));
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <button className="secondary" onClick={open} disabled={loading}>
        <FileText size={16} /> {loading ? "Opening PDF…" : "Show AI analysis"}
      </button>
      {error && <p role="alert" className="error">{error}</p>}
      <dialog ref={dialog} className="pdf-dialog" aria-label="AI analysis PDF" onClose={() => {
        setPdf(null);
        setUrl("");
      }}>
        <div className="pdf-toolbar">
          <h2>AI analysis</h2>
          {url && <a href={url} download={`water-assessment-${id}.pdf`}>Download PDF</a>}
          <form method="dialog"><button className="secondary">Close</button></form>
        </div>
        {url && <iframe src={url} title="Water quality assessment PDF" />}
      </dialog>
    </>
  );
}
function Report({ r, retry }: { r: Reading; retry?: () => void }) {
  return (
    <section className="panel report">
      <div className="section-head">
        <span className="tile">
          <FileText />
        </span>
        <div>
          <h2>Water quality assessment</h2>
          <small>
            {r.generated_at
              ? stamp(r.generated_at)
              : "Report for the current sample"}
          </small>
        </div>
        <span className="chip">
          {r.status === "ready"
            ? "Generated"
            : r.status === "failed" || r.status === "legacy"
              ? "Unavailable"
              : "Generating"}
        </span>
      </div>
      {r.report ? (
        <>
          <p>{r.report.summary}</p>
          <h3>Observations</h3>
          <ul>
            {r.report.observations.map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
          <h3>Follow-up</h3>
          <p>{r.report.follow_up}</p>
          <p><small>Groq · {r.model}</small></p>
          <PdfAnalysis key={r.id} id={r.id} />
        </>
      ) : (
        <div className="notice">
          {r.status === "failed"
            ? r.error
            : r.status === "legacy"
              ? "PDF analysis is unavailable for this earlier reading."
              : "Your reading is saved. The assessment is being prepared."}{" "}
          {r.status === "failed" && retry && (
            <button className="textbtn" onClick={retry}>
              Retry report
            </button>
          )}
        </div>
      )}
    </section>
  );
}
function Metrics({ r }: { r: Reading | null }) {
  return (
    <div className="metrics">
      {parameters.map((k) => {
        const Icon = icons[k];
        return (
          <div className={"metric " + k} key={k}>
            <div className="metric-head">
              <span className="tile">
                <Icon size={20} />
              </span>
              <span>{meta[k][0]}</span>
            </div>
            <strong>
              {r ? r[k] : "—"} <small>{meta[k][1]}</small>
            </strong>
          </div>
        );
      })}
    </div>
  );
}
function Trend({ rows }: { rows: Dashboard["trend"] }) {
  const [key, select] = useState<Parameter>("tds");
  const values = rows.map((r) => r[key]),
    low = Math.min(...values),
    high = Math.max(...values);
  const times = rows.map((r) => Date.parse(r.measured_at));
  const pts = values.map((v, i) => [
    10 +
      (580 * (times[i] - times[0])) / (times[times.length - 1] - times[0] || 1),
    110 - (90 * (v - low)) / (high - low || 1),
  ]);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Measurement trend</h2>
          <small>Latest 24 samples</small>
        </div>
        <select
          aria-label="Chart parameter"
          value={key}
          onChange={(e) => select(e.target.value as Parameter)}
        >
          {parameters.map((k) => (
            <option key={k} value={k}>
              {meta[k][0]}
            </option>
          ))}
        </select>
      </div>
      {rows.length < 2 ? (
        <div className="empty small">
          <Activity />
          <p>Two readings are needed to show a trend.</p>
        </div>
      ) : (
        <>
          <div className="plot">
            <div className="axis">
              <small>{high}</small>
              <small>{low}</small>
            </div>
            <svg
              role="img"
              aria-label={
                meta[key][0] +
                " trend, " +
                low +
                " to " +
                high +
                " " +
                meta[key][1]
              }
              viewBox="0 0 600 135"
              preserveAspectRatio="none"
            >
              {[20, 65, 110].map((y) => (
                <path
                  key={y}
                  d={"M0 " + y + "H600"}
                  stroke="#dce8e3"
                  strokeDasharray="3 5"
                />
              ))}
              <polyline
                points={pts.map((p) => p.join(",")).join(" ")}
                fill="none"
                stroke="#158365"
                strokeWidth="3"
              />
              {pts.map(([x, y], i) => (
                <circle key={i} cx={x} cy={y} r="4" fill="#158365">
                  <title>
                    {stamp(rows[i].measured_at)} · {values[i]} {meta[key][1]}
                  </title>
                </circle>
              ))}
            </svg>
          </div>
          <div className="ends">
            <small>{stamp(rows[0].measured_at)}</small>
            <small>{stamp(rows[rows.length - 1].measured_at)}</small>
          </div>
        </>
      )}
    </section>
  );
}
function Overview() {
  const [data, save] = useState<Dashboard | null>(null),
    [error, fail] = useState(""),
    [busy, working] = useState(false);
  useEffect(() => {
    let active = true;
    async function poll() {
      try {
        const d = await api<Dashboard>("/dashboard");
        if (active) save(d);
      } catch (e) {
        if (active) fail(message(e));
      }
    }
    void poll();
    const timer = setInterval(poll, 4000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  async function act(path: string) {
    working(true);
    fail("");
    try {
      await api(path, "POST");
      save(await api<Dashboard>("/dashboard"));
    } catch (e) {
      fail(message(e));
    } finally {
      working(false);
    }
  }
  const r = data?.latest ?? null;
  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">
            <span /> MONITORING WORKSPACE
          </div>
          <h1>Overview</h1>
          <p>Water parameters and the latest assessment.</p>
        </div>
        <button
          className="primary"
          disabled={busy}
          onClick={() => act("/refresh")}
        >
          <RefreshCw size={16} />
          {busy ? "Refreshing…" : "Manual refresh"}
        </button>
      </div>
      {(error || data?.fetch_error) && (
        <p role="alert" className="error">
          {error || data?.fetch_error}
        </p>
      )}
      <div className="station">
        <Radio />
        <div>
          <b>Sensor station</b>
          <small>
            {r
              ? "Measured " + stamp(r.measured_at)
              : data
                ? "Waiting for the first sensor reading"
                : "Loading station…"}
          </small>
        </div>
        {data?.pull_enabled && <div className="next">
          <Clock3 size={16} />
          <span>
            Next refresh
            <br />
            <b>
              {data.next_fetch ? stamp(data.next_fetch) : "Waiting for first fetch"}
            </b>
          </span>
        </div>}
      </div>
      <Metrics r={r} />
      {r && Date.now() - Date.parse(r.measured_at) > 3600000 && (
        <p className="notice">The latest sample is more than one hour old.</p>
      )}
      <Trend rows={data?.trend ?? []} />
      {r ? (
        <Report r={r} retry={() => act("/reports/" + r.id + "/retry")} />
      ) : (
        <section className="panel">
          <div className="section-head">
            <span className="tile">
              <FileText />
            </span>
            <h2>Water quality assessment</h2>
          </div>
          <p className="muted">
            An analysis will appear after the first sensor reading arrives.
          </p>
        </section>
      )}
    </>
  );
}
function Archive() {
  const [page, setPage] = useState(1),
    [date, setDate] = useState(""),
    [list, save] = useState<{ items: Summary[]; total: number } | null>(null),
    [detail, open] = useState<Reading | null>(null),
    [error, fail] = useState("");
  useEffect(() => {
    let active = true;
    save(null);
    fail("");
    const query = new URLSearchParams({ page: String(page) });
    if (date) query.set("date", date);
    api<{ items: Summary[]; total: number }>("/reports?" + query)
      .then((v) => active && save(v))
      .catch((e) => active && fail(message(e)));
    return () => {
      active = false;
    };
  }, [page, date]);
  function chooseDate(value: string) {
    setPage(1);
    setDate(value);
  }
  async function view(id: string) {
    try {
      open(await api<Reading>("/reports/" + id));
      fail("");
    } catch (e) {
      fail(message(e));
    }
  }
  return (
    <>
      <div className="eyebrow">
        <span /> MONITORING WORKSPACE
      </div>
      <h1>Report history</h1>
      <p className="subtitle">Review assessments from earlier measurements.</p>
      {error && <p className="error">{error}</p>}
      {detail ? (
        <>
          <button className="secondary back" onClick={() => open(null)}>
            <ArrowLeft size={16} /> Back to history
          </button>
          <div className="station">
            <BookOpen />
            <div>
              <b>Sensor sample</b>
              <small>Measured {stamp(detail.measured_at)}</small>
            </div>
          </div>
          <Metrics r={detail} />
          <Report r={detail} />
        </>
      ) : (
        <section className="panel">
          <div className="section-head">
            <h2>Sensor readings</h2>
            <span className="chip">{list?.total ?? "…"} total</span>
          </div>
          <div className="history-filter">
            <label htmlFor="measurement-date">Measurement date (IST)</label>
            <input id="measurement-date" type="date" value={date}
              onChange={(event) => chooseDate(event.target.value)} />
            {date && <button className="secondary" onClick={() => chooseDate("")}>Clear date</button>}
          </div>
          {list?.items.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Sample</th>
                    <th>Measurement time</th>
                    <th>Report generated</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {list.items.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <b>Sensor</b>
                        <small>{r.sample_id}</small>
                      </td>
                      <td>{stamp(r.measured_at)}</td>
                      <td>{r.generated_at ? stamp(r.generated_at) : r.status === "pending" ? "Generating" : "Unavailable"}</td>
                      <td>
                        <button
                          className="secondary"
                          onClick={() => view(r.id)}
                        >
                          View <ChevronRight size={14} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">
              <FileText />
              <p>
                {list
                  ? date ? "No readings for this date." : "Your sensor readings will appear here."
                  : "Loading readings…"}
              </p>
            </div>
          )}
          {list && list.total > 10 && (
            <div className="pages">
              <button disabled={page === 1} onClick={() => setPage(page - 1)}>
                Previous
              </button>{" "}
              Page {page}{" "}
              <button
                disabled={page * 10 >= list.total}
                onClick={() => setPage(page + 1)}
              >
                Next
              </button>
            </div>
          )}
        </section>
      )}
    </>
  );
}
function App() {
  const [session, signed] = useState<Session | null>(null),
    [ready, boot] = useState(false),
    [route, navigate] = useState(location.pathname),
    [error, fail] = useState("");
  function go(path: string) {
    history.pushState({}, "", path);
    navigate(path);
  }
  useEffect(() => {
    subscribe(signed);
    restore()
      .catch(() => fail("Unable to connect to the server."))
      .finally(() => boot(true));
    const pop = () => navigate(location.pathname);
    addEventListener("popstate", pop);
    return () => removeEventListener("popstate", pop);
  }, []);
  useEffect(() => {
    if (ready && session && route != "/history" && route != "/dashboard") {
      history.replaceState({}, "", "/dashboard");
      navigate("/dashboard");
    }
  }, [session, ready, route]);
  if (!ready)
    return (
      <main className="loading">
        <Brand />
        <p>Opening workspace…</p>
      </main>
    );
  if (!session)
    return (
      <>
        {error && <div className="error">{error}</div>}
        <Login />
      </>
    );
  return (
    <div className="shell">
      <aside>
        <Brand />
        <div className="nav-label">WORKSPACE</div>
        <nav>
          {[
            ["/dashboard", "Overview", LayoutDashboard],
            ["/history", "Report history", History],
          ].map(([path, label, icon]) => {
            const Icon = icon as typeof History;
            return (
              <button
                key={String(path)}
                className={route === path ? "active" : ""}
                onClick={() => go(String(path))}
              >
                <Icon size={18} />
                {String(label)}
              </button>
            );
          })}
        </nav>
        <div className="account">
          <span>{session.email.slice(0, 1).toUpperCase()}</span>
          <small>{session.email}</small>
          <button
            title="Sign out"
            aria-label="Sign out"
            onClick={async () => {
              try {
                await api("/auth/logout", "POST");
                setSession(null);
                go("/login");
              } catch (e) {
                fail(message(e));
              }
            }}
          >
            <LogOut size={17} />
          </button>
        </div>
      </aside>
      <main className="content">
        <header>
          <Waves size={17} /> Water monitoring <ChevronRight size={14} />
          <b>{route === "/history" ? "Report history" : "Overview"}</b>
        </header>
        <article>
          {error && <p className="error">{error}</p>}
          {route === "/history" ? <Archive /> : <Overview />}
        </article>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

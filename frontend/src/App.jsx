import React, { useEffect, useState } from "react";

const PAGES = {
  "/": "Home",
  "/how-to-use": "How to use",
  "/understanding-the-map": "Understanding the map",
  "/price-calculation": "Price calculation",
};

const time = (seconds) => {
  if (!Number.isFinite(seconds)) return "—";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? `${hours}h ${minutes}m` : `${minutes}m`;
};

function Header({ page, navigate }) {
  const [open, setOpen] = useState(false);
  return <header><nav className="navbar">
    <button className="brand" onClick={() => navigate("/")}>Delhi Metro Price Map</button>
    <button className="nav-toggle" onClick={() => setOpen(!open)} aria-label="Toggle navigation">☰</button>
    <div className={`nav-links ${open ? "open" : ""}`}>{Object.entries(PAGES).map(([path, label]) =>
      <button className={page === path ? "active" : ""} key={path} onClick={() => { navigate(path); setOpen(false); }}>{label}</button>)}</div>
  </nav></header>;
}

function Footer() { return <footer><p className="footer-title">Plan the fare, then plan the journey.</p><p>This tool shows where a Delhi Metro journey crosses into a new fare level.</p><div className="copyright">© 2026 Delhi Metro Price Map</div></footer>; }

function StationSearch({ label, selected, choose, excludedCode }) {
  const [input, setInput] = useState(selected?.name ?? "");
  const [stations, setStations] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  useEffect(() => setInput(selected?.name ?? ""), [selected]);
  useEffect(() => {
    if (!input.trim() || input === selected?.name) { setStations([]); return undefined; }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const answer = await fetch(`/api/stations?q=${encodeURIComponent(input)}&limit=12`, { signal: controller.signal });
        const data = await answer.json();
        setStations((data.stations ?? []).filter((station) => station.code !== excludedCode)); setIsOpen(true);
      } catch (error) { if (error.name !== "AbortError") setStations([]); }
      finally { setLoading(false); }
    }, 220);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [input, selected, excludedCode]);
  return <div className="field"><label>{label}</label><div className="station-search">
    <input value={input} placeholder="Search for a station" autoComplete="off" onFocus={() => stations.length && setIsOpen(true)} onChange={(event) => { setInput(event.target.value); choose(null); }} />
    {isOpen && <div className="station-dropdown">{loading ? <p className="dropdown-message">Searching stations…</p> : stations.length ? stations.map((station) =>
      <button type="button" className="station-option" key={station.code} onMouseDown={(event) => event.preventDefault()} onClick={() => { choose(station); setInput(station.name); setIsOpen(false); }}><span><strong>{station.name}</strong><small>{station.code}</small></span><em>{station.lines.map((line) => `Line ${line.lineNo}`).join(" · ")}</em></button>) : <p className="dropdown-message">No stations found</p>}</div>}
  </div></div>;
}

function Results({ data }) {
  if (!data) return <section className="result-card empty-result"><h2>Your fare-hop table will appear here</h2><p>Choose both stations, then select “Show price hops”.</p></section>;
  const { journey, priceHops } = data;
  return <section className="result-card"><div className="journey-summary"><div><p className="eyebrow">Selected journey</p><h2>{journey.from.name} <span>→</span> {journey.to.name}</h2></div><div className="summary-numbers"><b>₹{journey.totalFare ?? "—"}</b><span>{time(journey.totalTimeSeconds)} · {journey.stationCount} stations</span></div></div>
    <div className="table-wrap"><table><thead><tr><th>Station</th><th>Line</th><th>Fare</th><th>Arrival time</th></tr></thead><tbody>{priceHops.map((hop) => <tr key={hop.stopIndex}><td><strong>{hop.station.name}</strong><small>{hop.station.code} · {hop.isPriceHop ? "Fare change" : "Destination"}</small></td><td>{hop.line.name ?? "—"}</td><td className="fare">{hop.fareAvailable ? `₹${hop.fare}` : "Not available"}</td><td>{time(hop.arrivalTimeSeconds)}</td></tr>)}</tbody></table></div>
    {priceHops.some((hop) => !hop.fareAvailable) && <p className="data-note">Some intermediate fare entries are not in the source data yet and are shown as unavailable.</p>}
  </section>;
}

function Home() {
  const [from, setFrom] = useState(null), [to, setTo] = useState(null), [data, setData] = useState(null), [error, setError] = useState(""), [loading, setLoading] = useState(false);
  async function submit(event) { event.preventDefault(); setError(""); setData(null); if (!from || !to) return setError("Select both stations from the search results."); if (from.code === to.code) return setError("Choose two different stations."); setLoading(true); try { const response = await fetch(`/api/journeys?from=${from.code}&to=${to.code}`); const payload = await response.json(); if (!response.ok) throw new Error(payload.error ?? "Unable to find this journey."); setData(payload); } catch (reason) { setError(reason.message); } finally { setLoading(false); } }
  return <main><section className="search-panel"><p className="eyebrow">Delhi Metro fare explorer</p><h1>Find your metro price hops</h1><p className="lead">See where your fare changes, with the metro line and estimated arrival time at every hop.</p><form onSubmit={submit}><div className="search-grid"><StationSearch label="Current station" selected={from} choose={setFrom} excludedCode={to?.code} /><StationSearch label="Destination station" selected={to} choose={setTo} excludedCode={from?.code} /></div><button className="primary-button" disabled={loading}>{loading ? "Finding route…" : "Show price hops"}</button></form>{error && <p className="error-message">{error}</p>}</section><Results data={data} /></main>;
}

const AboutPage = ({ kind }) => {
  const content = {
    how: ["How to use the fare map", ["Choose where you are", "Start typing a station and select the matching result. Its code and served lines are retained automatically."], ["Choose where you are going", "Select the destination in the second search box. The route works in either direction."], ["Read the fare hops", "The result lists every fare change and the final station, with its line and arrival time."]],
    map: ["Understanding the price map", ["Fare hops, not every stop", "A fare hop is the first station at a new fare level from your selected origin."], ["Time stays cumulative", "Arrival time is measured from your first station and includes recorded interchange time."]],
    fare: ["Price calculation", ["Origin", "Every fare in the table is calculated from your selected current station."], ["Route", "The source route determines the stations, metro line and interchange timings shown."], ["Fare tiers", "A row appears when the stored fare changes. The final station is always included."]],
  }[kind];
  return <main><section className={`info-panel ${kind === "map" ? "split-panel" : ""}`}>{kind === "map" && <div className="map-orbit"><i/><i/><i/><strong>₹</strong></div>}<div><p className="eyebrow">{kind === "how" ? "A simple three-step tool" : "What the data represents"}</p><h1>{content[0]}</h1><div className={kind === "map" ? "explanation" : "steps"}>{content.slice(1).map((item, index) => <article key={item[0]}>{kind === "how" && <b>0{index + 1}</b>}<h2>{item[0]}</h2><p>{item[1]}</p></article>)}</div>{kind === "fare" && <p className="data-note">Unavailable fares are labelled explicitly rather than estimated.</p>}</div></section></main>;
};

export function App() {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => { const onPop = () => setPath(window.location.pathname); window.addEventListener("popstate", onPop); return () => window.removeEventListener("popstate", onPop); }, []);
  const navigate = (next) => { window.history.pushState({}, "", next); setPath(next); };
  const Page = path === "/how-to-use" ? () => <AboutPage kind="how" /> : path === "/understanding-the-map" ? () => <AboutPage kind="map" /> : path === "/price-calculation" ? () => <AboutPage kind="fare" /> : Home;
  return <div className="app-shell"><Header page={path} navigate={navigate}/><Page/><Footer/></div>;
}

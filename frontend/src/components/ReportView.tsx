import { ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { useApp } from "../AppContext";
import { apiToCents, formatCents } from "../lib/money";
import { useFetch } from "../lib/useFetch";
import { Pager } from "./common";
import type { ReportDto } from "../types";

const fd = (iso: string) => iso.split("-").reverse().join("/");

export function cellText(type: string, v: unknown, key = ""): string {
  if (v === null || v === undefined || v === "") return "";
  if (type === "money") {
    const c = apiToCents(String(v));
    return c === 0 && (key === "debit" || key === "credit") ? "" : formatCents(c);
  }
  if (type === "date") return fd(String(v));
  return String(v);
}

/** Generic report screen: the server returns columns + rows; this only renders them and offers the exports. */
export default function ReportView({ path, params, ready = true, absolute = false, children }: {
  path: string; absolute?: boolean; params: Record<string, string | number | undefined | null>; ready?: boolean; children?: ReactNode;
}) {
  const { company, fiscalYear } = useApp();
  const [page, setPage] = useState(1);
  const base = absolute ? `/companies/${company?.id}/${path}/` : `/companies/${company?.id}/reports/${path}/`;
  const query = { fiscal_year: fiscalYear?.id, ...params };
  const key = JSON.stringify([company?.id, fiscalYear?.id, path, params]);
  const [lastKey, setLastKey] = useState(key);
  if (key !== lastKey) { setLastKey(key); setPage(1); }
  const { data, error, loading } = useFetch(
    () => (company && fiscalYear && ready ? api<ReportDto>(base + qs({ ...query, page })) : Promise.resolve(null)),
    [key, page, ready]);
  const exportHref = (fmt: string, extra = {}) => "/api" + base + qs({ ...query, format: fmt, ...extra });

  return (
    <div>
      <div className="toolbar">
        {children}
        {data && (
          <span className="exports">
            <a className="btn" data-testid="export-pdf" href={exportHref("pdf")}>PDF</a>
            <a className="btn" data-testid="export-xlsx" href={exportHref("xlsx")}>Excel</a>
            <a className="btn" data-testid="export-csv" href={exportHref("csv")}>CSV</a>
          </span>
        )}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {loading && !data && <p className="muted">Chargement…</p>}
      {data && (
        <>
          <h3>{data.title}</h3>
          <p className="muted">{data.subtitle}</p>
          <table className="grid" data-testid="report">
            <thead><tr>{data.columns.map((c) => <th key={c.key} className={c.type === "money" || c.type === "int" ? "num" : ""}>{c.label}</th>)}</tr></thead>
            <tbody>
              {data.rows.map((r, i) => {
                if (r._kind === "group") return <tr key={i} className="group-row"><td colSpan={data.columns.length}><strong>{String(r.label)}</strong></td></tr>;
                const cls = r._kind === "total" ? "total-row" : r._kind === "opening" ? "opening-row" : "";
                return (
                  <tr key={i} className={cls}>
                    {data.columns.map((c, ci) => {
                      const text = cellText(c.type, r[c.key], c.key);
                      const num = c.type === "money" || c.type === "int";
                      const link = r.entry_id && (c.key === "number" || c.key === "piece") && text
                        ? <Link to={`/compta/ecritures?open=${r.entry_id}`} title="Voir l'écriture">{text}</Link> : text;
                      return <td key={c.key} className={num ? "num" : ""}>{ci === 0 || cls ? (cls === "total-row" ? <strong>{link}</strong> : link) : link}</td>;
                    })}
                  </tr>
                );
              })}
              {!data.rows.length && <tr><td colSpan={data.columns.length} className="muted">Aucune donnée pour ces critères.</td></tr>}
            </tbody>
            {data.totals && (
              <tfoot><tr>{data.columns.map((c, i) => (
                <th key={c.key} className={c.type === "money" || c.type === "int" ? "num" : ""}>
                  {i === 0 ? "Total" : data.totals && c.key in data.totals ? cellText("money", data.totals[c.key]) : ""}
                </th>))}</tr></tfoot>
            )}
          </table>
          {data.pages > 1 && <Pager page={data.page} pages={data.pages} count={data.count} onPage={setPage} />}
        </>
      )}
    </div>
  );
}

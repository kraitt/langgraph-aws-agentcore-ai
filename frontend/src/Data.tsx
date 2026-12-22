import { useEffect, useState } from "react";
import type { DataPage, DataTable } from "./records";
import { listDataTables, readDataTable } from "./api";
import { RecordPreview, RecordView } from "./RecordView";
import { text } from "./records";
import { Empty, Loading, PageHeader } from "./ui";

/** The backend's refusal in its own words, or what to do when it can't be
 * reached: a fetch that never connects, or the dev server's empty 502 when the
 * backend is down. This page doesn't read again on its own, so it says to
 * press Refresh. */
function Trouble({ error, what }: Readonly<{ error: unknown; what: string }>) {
  if (error instanceof TypeError || error instanceof SyntaxError) {
    return (
      <p className="alert" role="alert">
        {what} can&apos;t be loaded. Check that the backend is running with{" "}
        <code>npm run dev</code>, then press Refresh.
      </p>
    );
  }
  return (
    <p className="alert" role="alert">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

/** Our tables to choose from, in alphabetical order. */
function Tables({
  tables,
  shown,
}: Readonly<{ tables: DataTable[]; shown?: string }>) {
  const sorted = [...tables].sort((a, b) => a.name.localeCompare(b.name));
  return (
    <nav className="data-tables" aria-label="Tables">
      {sorted.map((table) => (
        <a
          key={table.name}
          href={`#/data/${table.name}`}
          title={table.table_name}
          aria-current={table.name === shown ? "page" : undefined}
        >
          {table.name}
        </a>
      ))}
    </nav>
  );
}

/** A page's items as rows, each opening to its whole record. */
function Items({ page, first }: Readonly<{ page: DataPage; first: boolean }>) {
  if (page.items.length === 0) {
    return (
      <Empty>{first ? "This table has no items." : "No more items."}</Empty>
    );
  }
  const { name, keys } = page.table;
  return (
    <ul className="data-items" aria-label={`Items in ${name}`}>
      {page.items.map((item) => {
        const key = keys.map((field) => text(item[field])).join(" · ");
        return (
          <li key={key}>
            <details>
              <summary className="data-row">
                <code>{key}</code>
                <RecordPreview item={item} keys={keys} />
              </summary>
              <RecordView item={item} keys={keys} />
            </details>
          </li>
        );
      })}
    </ul>
  );
}

interface Loaded {
  after: string;
  page: DataPage;
}

/** The table shown: its page of items, or why it can't be shown, and the way
 * to the pages before and after. Keyed by the table, so choosing another
 * starts it at page 1 and leaves the list of tables as it is. */
function Shown({ table, reads }: Readonly<{ table: string; reads: number }>) {
  const [markers, setMarkers] = useState([""]);
  const [loaded, setLoaded] = useState<Loaded>();
  const [trouble, setTrouble] = useState<unknown>();
  const after = markers[markers.length - 1];

  useEffect(() => {
    let active = true;
    readDataTable(table, after).then(
      (found) => {
        if (!active) return;
        setLoaded({ after, page: found });
        setTrouble(undefined);
      },
      (error: unknown) => {
        if (active) setTrouble(error);
      },
    );
    return () => {
      active = false;
    };
  }, [table, after, reads]);

  const page = loaded?.after === after ? loaded.page : undefined;
  const next = page?.next;
  return (
    <>
      {trouble !== undefined && (
        <Trouble error={trouble} what={`The table ${table}`} />
      )}
      {!page && trouble === undefined && <Loading what={table} />}
      {page && <Items page={page} first={markers.length === 1} />}
      <div className="data-paging">
        <button
          type="button"
          className="quiet"
          disabled={markers.length === 1}
          onClick={() => {
            setMarkers((stack) => stack.slice(0, -1));
          }}
        >
          Previous page
        </button>
        <span>{`Page ${String(markers.length)}`}</span>
        <button
          type="button"
          className="quiet"
          disabled={!next}
          onClick={() => {
            if (next) setMarkers((stack) => [...stack, next]);
          }}
        >
          Next page
        </button>
      </div>
    </>
  );
}

/** Every record in our DynamoDB tables as it's stored, a table at a time and a
 * page at a time. It reads only when asked: on opening, on paging and on
 * Refresh. */
export function Data({ table }: Readonly<{ table?: string }>) {
  const [reads, setReads] = useState(0);
  const [tables, setTables] = useState<DataTable[]>();
  const [tablesTrouble, setTablesTrouble] = useState<unknown>();

  useEffect(() => {
    let active = true;
    listDataTables().then(
      (found) => {
        if (!active) return;
        setTables(found);
        setTablesTrouble(undefined);
      },
      (error: unknown) => {
        if (active) setTablesTrouble(error);
      },
    );
    return () => {
      active = false;
    };
  }, [reads]);

  return (
    <section className="page">
      <PageHeader
        title="Data"
        lede="Every record in our DynamoDB tables, as it's stored. Nothing here changes anything."
      >
        <button
          type="button"
          className="quiet"
          onClick={() => {
            setReads((count) => count + 1);
          }}
        >
          Refresh
        </button>
      </PageHeader>
      <div className="data-layout">
        <div>
          {tablesTrouble !== undefined && (
            <Trouble error={tablesTrouble} what="The tables" />
          )}
          {tables ? (
            <Tables tables={tables} shown={table} />
          ) : (
            tablesTrouble === undefined && <Loading what="the tables" />
          )}
        </div>
        <div className="panel data-panel">
          {table ? (
            <Shown key={table} table={table} reads={reads} />
          ) : (
            <Empty>Choose a table to see its items.</Empty>
          )}
        </div>
      </div>
    </section>
  );
}

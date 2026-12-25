import { useEffect, useState } from "react";

import {
  FIELD_LABELS,
  type WeatherField,
  type WeatherRecord,
} from "../types";

interface WeatherTableProps {
  records: WeatherRecord[];
  fields: WeatherField[];
}

const PAGE_SIZE = 20;

function formatValue(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return value.toFixed(2);
}

export function WeatherTable({ records, fields }: WeatherTableProps) {
  const [currentPage, setCurrentPage] = useState(1);

  useEffect(() => {
    setCurrentPage(1);
  }, [records]);

  if (records.length === 0) {
    return (
      <div className="table-placeholder">
        No measurements returned for this range.
      </div>
    );
  }

  const totalPages = Math.max(1, Math.ceil(records.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, totalPages);
  const startIndex = (safePage - 1) * PAGE_SIZE;
  const endIndex = Math.min(startIndex + PAGE_SIZE, records.length);
  const visibleRecords = records.slice(startIndex, endIndex);

  return (
    <div className="table-container">
      <div className="table-wrapper">
        <table className="weather-table">
          <thead>
            <tr>
              <th>Datetime (Europe/Madrid)</th>
              {fields.map((field) => (
                <th key={field} className="numeric">
                  {FIELD_LABELS[field]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRecords.map((record, index) => (
              <tr key={`${record.datetime}-${startIndex + index}`}>
                <td className="mono">{record.datetime}</td>
                {fields.map((field) => (
                  <td key={field} className="numeric mono">
                    {formatValue(record[field])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <nav className="pagination" aria-label="Weather table pagination">
        <span className="pagination-info">
          Showing {startIndex + 1}–{endIndex} of {records.length} rows
        </span>
        <div className="pagination-controls">
          <button
            type="button"
            className="button-secondary pagination-button"
            disabled={safePage <= 1}
            onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
          >
            ← Previous
          </button>
          <span className="pagination-page">
            Page {safePage} of {totalPages}
          </span>
          <button
            type="button"
            className="button-secondary pagination-button"
            disabled={safePage >= totalPages}
            onClick={() =>
              setCurrentPage((page) => Math.min(totalPages, page + 1))
            }
          >
            Next →
          </button>
        </div>
      </nav>
    </div>
  );
}

"use client";

import { useEffect, useId, useRef, useState } from "react";
import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
  type PaginationState,
} from "@tanstack/react-table";
import { Search } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

interface DataTableProps<TData, TValue> {
  columns: ColumnDef<TData, TValue>[];
  data: TData[];
  searchPlaceholder?: string;
  caption?: string;
  onRowClick?: (row: TData) => void;
  pageSize?: number;
  toolbar?: React.ReactNode;
}

export function DataTable<TData, TValue>({
  columns,
  data,
  searchPlaceholder = "Search...",
  caption,
  onRowClick,
  pageSize = 25,
  toolbar,
}: DataTableProps<TData, TValue>) {
  const pageSizeLabelId = useId();
  const [sorting, setSorting] = useState<SortingState>([]);
  const [pagination, setPagination] = useState<PaginationState>({
    pageIndex: 0,
    pageSize,
  });
  const [urlReady, setUrlReady] = useState(false);
  const [globalFilter, setGlobalFilter] = useState("");
  const [density, setDensity] = useState("comfortable");
  const searchRef = useRef<HTMLInputElement>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const page = Number(params.get("page"));
    const sort = params.get("sort");
    // Initialize table state from the URL after hydration.
    if (Number.isInteger(page) && page > 0)
      setPagination((current) => ({ ...current, pageIndex: page - 1 }));
    if (sort && /^[a-zA-Z0-9_]+$/.test(sort))
      setSorting([{ id: sort, desc: params.get("dir") === "desc" }]);
    setUrlReady(true);
    let saved: string | null = null;
    try {
      saved = localStorage.getItem("triax-table-density");
    } catch {
      /* Keep comfortable density when storage is unavailable. */
    }
    if (saved === "compact") {
      // Restore the preference after hydration.
      setDensity(saved);
    }
    function handleKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (
        event.key === "/" &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !target?.closest("input, textarea, select, [contenteditable=true]")
      ) {
        event.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (
        (event.key.toLowerCase() === "j" || event.key.toLowerCase() === "k") &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !target?.closest(
          "input, textarea, select, [contenteditable=true], [role=dialog]",
        )
      ) {
        const links = Array.from(
          tableRef.current?.querySelectorAll("tbody tr") ?? [],
        )
          .map((row) => row.querySelector<HTMLElement>("a[href], button"))
          .filter((element): element is HTMLElement => Boolean(element));
        if (!links.length) return;
        const index = links.indexOf(document.activeElement as HTMLElement);
        if (index < 0 && target !== document.body) return;
        event.preventDefault();
        const next =
          event.key.toLowerCase() === "j"
            ? Math.min(index + 1, links.length - 1)
            : Math.max(index - 1, 0);
        links[next]?.focus();
      }
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, []);

  useEffect(() => {
    if (!urlReady) return;
    const params = new URLSearchParams(window.location.search);
    if (pagination.pageIndex > 0)
      params.set("page", String(pagination.pageIndex + 1));
    else params.delete("page");
    if (sorting[0]) {
      params.set("sort", sorting[0].id);
      params.set("dir", sorting[0].desc ? "desc" : "asc");
    } else {
      params.delete("sort");
      params.delete("dir");
    }
    const query = params.toString();
    window.history.replaceState(
      window.history.state,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`,
    );
  }, [urlReady, pagination.pageIndex, sorting]);

  const table = useReactTable({
    data,
    columns,
    state: { sorting, globalFilter, pagination },
    onSortingChange: setSorting,
    onPaginationChange: setPagination,
    onGlobalFilterChange: setGlobalFilter,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
  });

  return (
    <div ref={tableRef} className="dashboard-table-frame space-y-3">
      <div className="dashboard-table-toolbar">
        {toolbar && <div className="dashboard-table-filters">{toolbar}</div>}
        <div className="dashboard-table-search relative">
          <Search
            className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            ref={searchRef}
            value={globalFilter ?? ""}
            onChange={(e) => setGlobalFilter(e.target.value)}
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
            className="pl-8"
          />
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="outline" size="sm" />}>
            Columns
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {table
              .getAllLeafColumns()
              .filter((column) => column.getCanHide())
              .map((column) => (
                <DropdownMenuCheckboxItem
                  key={column.id}
                  checked={column.getIsVisible()}
                  onCheckedChange={(value) =>
                    column.toggleVisibility(Boolean(value))
                  }
                >
                  {typeof column.columnDef.header === "string"
                    ? column.columnDef.header
                    : column.id}
                </DropdownMenuCheckboxItem>
              ))}
            <DropdownMenuCheckboxItem
              checked={density === "compact"}
              onCheckedChange={(value) => {
                const next = value ? "compact" : "comfortable";
                setDensity(next);
                try {
                  localStorage.setItem("triax-table-density", next);
                } catch {
                  /* The setting remains active for this session. */
                }
              }}
            >
              Compact rows
            </DropdownMenuCheckboxItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <div
        className={`dashboard-data-table ${density === "compact" ? "dashboard-table-compact" : ""}`}
      >
        <Table>
          {caption && <caption className="sr-only">{caption}</caption>}
          <TableHeader>
            {table.getHeaderGroups().map((hg) => (
              <TableRow key={hg.id}>
                {hg.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  return (
                    <TableHead key={header.id}>
                      {header.isPlaceholder ? null : canSort ? (
                        <button
                          type="button"
                          onClick={header.column.getToggleSortingHandler()}
                          className="inline-flex items-center gap-1 font-medium hover:text-foreground"
                        >
                          {flexRender(
                            header.column.columnDef.header,
                            header.getContext(),
                          )}
                          {header.column.getIsSorted() && (
                            <span aria-hidden="true">
                              {header.column.getIsSorted() === "asc"
                                ? "+"
                                : "-"}
                            </span>
                          )}
                        </button>
                      ) : (
                        flexRender(
                          header.column.columnDef.header,
                          header.getContext(),
                        )
                      )}
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  onClick={
                    onRowClick ? () => onRowClick(row.original) : undefined
                  }
                  className={
                    onRowClick ? "cursor-pointer hover:bg-muted/50" : undefined
                  }
                >
                  {row.getVisibleCells().map((cell) => (
                    <TableCell
                      key={cell.id}
                      data-label={
                        typeof cell.column.columnDef.header === "string"
                          ? cell.column.columnDef.header
                          : cell.column.id
                      }
                    >
                      {flexRender(
                        cell.column.columnDef.cell,
                        cell.getContext(),
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell
                  colSpan={columns.length}
                  className="h-24 text-center text-muted-foreground"
                >
                  No matching results.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      {
        <div className="flex flex-wrap items-center justify-end gap-2">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span id={pageSizeLabelId}>Rows per page</span>
            <Select
              value={String(table.getState().pagination.pageSize)}
              onValueChange={(value) => {
                if (value) table.setPageSize(Number(value));
              }}
            >
              <SelectTrigger aria-labelledby={pageSizeLabelId} size="sm">
                <SelectValue>
                  {table.getState().pagination.pageSize}
                </SelectValue>
              </SelectTrigger>
              <SelectContent alignItemWithTrigger={false}>
                {[25, 50, 100].map((size) => (
                  <SelectItem key={size} value={String(size)}>
                    {size}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <span className="dashboard-table-count text-xs text-muted-foreground tabular-nums">
            {table.getFilteredRowModel().rows.length
              ? `${table.getState().pagination.pageIndex * table.getState().pagination.pageSize + 1}–${Math.min((table.getState().pagination.pageIndex + 1) * table.getState().pagination.pageSize, table.getFilteredRowModel().rows.length)} of ${table.getFilteredRowModel().rows.length}`
              : "0 items"}
          </span>
          <span className="text-xs text-muted-foreground tabular-nums">
            Page {table.getState().pagination.pageIndex + 1} of{" "}
            {Math.max(1, table.getPageCount())}
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => table.previousPage()}
            disabled={!table.getCanPreviousPage()}
            aria-label="Previous page"
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => table.nextPage()}
            disabled={!table.getCanNextPage()}
            aria-label="Next page"
          >
            Next
          </Button>
        </div>
      }
    </div>
  );
}

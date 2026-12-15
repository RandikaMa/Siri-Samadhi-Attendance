import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Eye,
  Loader2,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
import { StudentImportDialog } from "@/components/students/StudentImportDialog"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogMedia,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useToast } from "@/components/ui/toast"
import { useAuth } from "@/context/auth-context"
import { StudentAvatar } from "@/components/StudentAvatar"
import {
  deleteStudent,
  listStudents,
  parseApiError,
  type Student,
  type StudentListResponse,
} from "@/api"
import { formatDate } from "@/lib/format"

type SortColumn =
  | "admission_number"
  | "full_name"
  | "date_of_birth"
  | "admission_date"

const SORTABLE_COLUMNS: { key: SortColumn; label: string }[] = [
  { key: "admission_number", label: "Admission No." },
  { key: "full_name", label: "Full Name" },
  { key: "date_of_birth", label: "Date of Birth" },
  { key: "admission_date", label: "Admission Date" },
]

export default function StudentsList() {
  const { toast } = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === "admin"

  const [searchInput, setSearchInput] = useState("")
  const [search, setSearch] = useState("")
  const [year, setYear] = useState("all")
  const [sortBy, setSortBy] = useState<SortColumn>("admission_number")
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("asc")
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [refreshKey, setRefreshKey] = useState(0)

  const [data, setData] = useState<StudentListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const [deleteTarget, setDeleteTarget] = useState<Student | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [importOpen, setImportOpen] = useState(false)

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(searchInput.trim())
    }, 350)

    return () => window.clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    const controller = new AbortController()

    setLoading(true)
    setError("")

    listStudents(
      {
        search: search || undefined,
        admission_year: year === "all" ? undefined : Number(year),
        sort_by: sortBy,
        sort_order: sortOrder,
        page,
        page_size: pageSize,
      },
      controller.signal,
    )
      .then((result) => {
        if (controller.signal.aborted) return
        if (result.pages > 0 && page > result.pages) {
          setPage(result.pages)
          return
        }
        setData(result)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setData(null)
          setError(
            parseApiError(err, "Unable to load student records.").message,
          )
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })

    return () => {
      controller.abort()
    }
  }, [search, year, sortBy, sortOrder, page, pageSize, refreshKey])

  const hasFilters = search !== "" || year !== "all"
  const total = data?.total ?? 0
  const totalPages = Math.max(data?.pages ?? 1, 1)
  const rangeStart = total === 0 ? 0 : (page - 1) * pageSize + 1
  const rangeEnd = Math.min(page * pageSize, total)

  function handleSort(column: SortColumn) {
    setPage(1)
    if (sortBy === column) {
      setSortOrder((order) => (order === "asc" ? "desc" : "asc"))
      return
    }
    setSortBy(column)
    setSortOrder("asc")
  }

  function clearFilters() {
    setSearchInput("")
    setSearch("")
    setYear("all")
    setPage(1)
  }

  async function handleDelete() {
    if (!deleteTarget || deleting) return

    setDeleting(true)
    try {
      await deleteStudent(deleteTarget.id)
      toast({
        title: "Student deleted",
        description: `${deleteTarget.full_name} (${deleteTarget.admission_number}) was removed from the active student list.`,
        variant: "success",
      })
      setDeleteTarget(null)

      if (data && data.items.length === 1 && page > 1) {
        setPage((current) => current - 1)
      } else {
        setRefreshKey((key) => key + 1)
      }
    } catch (err) {
      toast({
        title: "Could not delete student",
        description: parseApiError(
          err,
          "Unable to delete the student record.",
        ).message,
        variant: "error",
      })
    } finally {
      setDeleting(false)
    }
  }

  return (
    <DashboardLayout
      title="Students"
      description="Manage student admissions and records."
      actions={
        <div className="flex items-center gap-2">
          <Button variant="outline" className="h-9 px-3" onClick={() => setImportOpen(true)}>
            <Upload />
            Import
          </Button>
          <Button asChild className="h-9 px-3">
            <Link to="/students/new">
              <UserPlus />
              Add Student
            </Link>
          </Button>
        </div>
      }
    >
      <div className="overflow-hidden rounded-xl bg-card text-sm ring-1 ring-foreground/10">
        <div className="flex flex-col gap-4 border-b p-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <h2 className="font-heading text-base font-medium">
              Student records
            </h2>
            <p className="mt-0.5 text-sm text-muted-foreground">
              {data
                ? `${data.total_students} student${
                    data.total_students === 1 ? "" : "s"
                  } on record${
                    hasFilters ? ` · ${data.total} matching` : ""
                  }`
                : "Loading student records..."}
            </p>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative w-full sm:w-72">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchInput}
                onChange={(event) => {
                  setSearchInput(event.target.value)
                  setPage(1)
                }}
                placeholder="Search by admission number or name"
                className="h-9 pr-8 pl-9"
                aria-label="Search students"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput("")
                    setSearch("")
                    setPage(1)
                  }}
                  className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                  aria-label="Clear search"
                >
                  <X className="size-3.5" />
                </button>
              )}
            </div>

            <Select
              value={year}
              onValueChange={(value) => {
                setYear(value)
                setPage(1)
              }}
            >
              <SelectTrigger className="h-9 w-full sm:w-44" aria-label="Filter by admission year">
                <SelectValue placeholder="All admission years" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All admission years</SelectItem>
                {(data?.admission_years ?? []).map((admissionYear) => (
                  <SelectItem
                    key={admissionYear}
                    value={String(admissionYear)}
                  >
                    {admissionYear}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        <Table>
          <TableHeader>
            <TableRow>
              {SORTABLE_COLUMNS.map((column) => {
                const active = sortBy === column.key
                return (
                  <TableHead
                    key={column.key}
                    aria-sort={
                      active
                        ? sortOrder === "asc"
                          ? "ascending"
                          : "descending"
                        : "none"
                    }
                  >
                    <button
                      type="button"
                      onClick={() => handleSort(column.key)}
                      className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.14em] text-muted-foreground transition-colors hover:text-foreground"
                    >
                      {column.label}
                      {active ? (
                        sortOrder === "asc" ? (
                          <ArrowUp className="size-3.5" />
                        ) : (
                          <ArrowDown className="size-3.5" />
                        )
                      ) : (
                        <ArrowUpDown className="size-3.5 opacity-40" />
                      )}
                    </button>
                  </TableHead>
                )
              })}
              <TableHead>Telephone Number</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>

          <TableBody>
            {loading &&
              Array.from({ length: Math.min(pageSize, 6) }).map((_, index) => (
                <TableRow key={`skeleton-${index}`}>
                  <TableCell colSpan={6}>
                    <Skeleton className="h-6 w-full" />
                  </TableCell>
                </TableRow>
              ))}

            {!loading && error && (
              <TableRow>
                <TableCell colSpan={6} className="py-12">
                  <div className="flex flex-col items-center gap-4 text-center">
                    <AlertCircle className="size-8 text-destructive" />
                    <div>
                      <p className="font-medium text-foreground">
                        Unable to load students
                      </p>
                      <p className="text-sm text-muted-foreground">{error}</p>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setRefreshKey((key) => key + 1)}
                    >
                      <RefreshCw />
                      Try again
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            )}

            {!loading && !error && data && data.items.length === 0 && (
              <TableRow>
                <TableCell colSpan={6} className="py-14">
                  <div className="flex flex-col items-center gap-4 text-center">
                    <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
                      <Users className="size-6" />
                    </div>
                    <div>
                      <p className="font-medium text-foreground">
                        {hasFilters
                          ? "No students match your filters"
                          : "No students registered yet"}
                      </p>
                      <p className="mt-1 text-sm text-muted-foreground">
                        {hasFilters
                          ? "Try a different name, admission number, or admission year."
                          : "Register the first student to begin building the student list."}
                      </p>
                    </div>
                    {hasFilters ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={clearFilters}
                      >
                        Clear filters
                      </Button>
                    ) : (
                      <div className="flex flex-col items-center gap-2">
                        <Button asChild size="sm">
                          <Link to="/students/new">
                            <UserPlus />
                            Add Student
                          </Link>
                        </Button>
                        <Button
                          type="button"
                          variant="link"
                          size="sm"
                          className="h-auto p-0 text-xs"
                          onClick={() => setImportOpen(true)}
                        >
                          or import multiple students from a file
                        </Button>
                      </div>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            )}

            {!loading &&
              !error &&
              data?.items.map((student) => (
                <TableRow key={student.id}>
                  <TableCell>
                    <Badge variant="outline" className="font-mono">
                      {student.admission_number}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Link
                      to={`/students/${student.id}`}
                      className="flex items-center gap-3 rounded-lg py-0.5"
                    >
                      <StudentAvatar name={student.full_name} size="sm" />
                      <span className="font-medium text-foreground underline-offset-4 hover:text-primary hover:underline">
                        {student.full_name}
                      </span>
                    </Link>
                  </TableCell>
                  <TableCell>{formatDate(student.date_of_birth)}</TableCell>
                  <TableCell>{formatDate(student.admission_date)}</TableCell>
                  <TableCell>{student.telephone_number || "-"}</TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        asChild
                        variant="ghost"
                        size="icon-sm"
                        title="View student"
                      >
                        <Link
                          to={`/students/${student.id}`}
                          aria-label={`View ${student.full_name}`}
                        >
                          <Eye />
                        </Link>
                      </Button>
                      <Button
                        asChild
                        variant="ghost"
                        size="icon-sm"
                        title="Edit student"
                      >
                        <Link
                          to={`/students/${student.id}/edit`}
                          aria-label={`Edit ${student.full_name}`}
                        >
                          <Pencil />
                        </Link>
                      </Button>
                      {isAdmin && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          className="text-destructive hover:text-destructive"
                          title="Delete student"
                          aria-label={`Delete ${student.full_name}`}
                          onClick={() => setDeleteTarget(student)}
                        >
                          <Trash2 />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
          </TableBody>
        </Table>

        <div className="flex flex-col gap-3 border-t p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-muted-foreground">
            {data
              ? `Showing ${rangeStart}–${rangeEnd} of ${total} student${
                  total === 1 ? "" : "s"
                }`
              : "Loading..."}
          </p>

          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <span className="text-sm text-muted-foreground">Rows</span>
              <Select
                value={String(pageSize)}
                onValueChange={(value) => {
                  setPageSize(Number(value))
                  setPage(1)
                }}
              >
                <SelectTrigger size="sm" className="w-18" aria-label="Rows per page">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="10">10</SelectItem>
                  <SelectItem value="25">25</SelectItem>
                  <SelectItem value="50">50</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setPage((current) => Math.max(1, current - 1))}
                disabled={loading || page <= 1}
              >
                <ChevronLeft />
                Previous
              </Button>
              <span className="text-sm text-muted-foreground">
                Page {page} of {totalPages}
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  setPage((current) => Math.min(totalPages, current + 1))
                }
                disabled={loading || page >= totalPages}
              >
                Next
                <ChevronRight />
              </Button>
            </div>
          </div>
        </div>
      </div>

      <StudentImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        onImported={() => setRefreshKey((key) => key + 1)}
      />

      <AlertDialog
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogMedia className="text-destructive">
              <Trash2 />
            </AlertDialogMedia>
            <AlertDialogTitle>Delete student record?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleteTarget
                ? `This will remove ${deleteTarget.full_name} (${deleteTarget.admission_number}) from the active student list. The record is soft-deleted and retained for audit purposes.`
                : "This will remove the student from the active student list."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={deleting}
              onClick={(event) => {
                event.preventDefault()
                void handleDelete()
              }}
            >
              {deleting && <Loader2 className="animate-spin" />}
              {deleting ? "Deleting..." : "Delete student"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </DashboardLayout>
  )
}

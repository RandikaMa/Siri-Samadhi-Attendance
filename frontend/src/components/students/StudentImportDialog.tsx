import { useEffect, useRef, useState, type FormEvent } from "react"
import {
  AlertCircle,
  CheckCircle2,
  CircleAlert,
  Download,
  FileSpreadsheet,
  Loader2,
  Upload,
  X,
} from "lucide-react"

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { useToast } from "@/components/ui/toast"
import { useAuth } from "@/context/auth-context"
import {
  downloadStudentImportTemplate,
  importStudents,
  parseApiError,
  type StudentImportResult,
} from "@/api"
import { cn } from "cn"

const MAX_FILE_BYTES = 5 * 1024 * 1024
const ALLOWED_EXTENSIONS = [".csv", ".xlsx", ".xlsm"]

type StudentImportDialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  onImported?: () => void
}

export function StudentImportDialog({
  open,
  onOpenChange,
  onImported,
}: StudentImportDialogProps) {
  const { toast } = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === "admin"

  const [file, setFile] = useState<File | null>(null)
  const [allowDuplicates, setAllowDuplicates] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [downloadingTemplate, setDownloadingTemplate] = useState(false)
  const [error, setError] = useState("")
  const [result, setResult] = useState<StudentImportResult | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const resetTimer = useRef<number | null>(null)

  function clearResetTimer() {
    if (resetTimer.current !== null) {
      window.clearTimeout(resetTimer.current)
      resetTimer.current = null
    }
  }

  useEffect(() => clearResetTimer, [])

  function reset() {
    clearResetTimer()
    setFile(null)
    setAllowDuplicates(false)
    setUploading(false)
    setDownloadingTemplate(false)
    setError("")
    setResult(null)
    if (inputRef.current) inputRef.current.value = ""
  }

  function handleOpenChange(next: boolean) {
    if (uploading) return
    clearResetTimer()
    onOpenChange(next)
    if (!next) {
      // Give the close animation a beat before resetting state.
      resetTimer.current = window.setTimeout(reset, 200)
    }
  }

  function handleFileChange(files: FileList | null) {
    const next = files?.[0] ?? null
    clearResetTimer()
    setResult(null)

    if (next) {
      const lowerName = next.name.toLowerCase()
      if (!ALLOWED_EXTENSIONS.some((extension) => lowerName.endsWith(extension))) {
        setFile(next)
        setError("Unsupported file type. Upload a .csv or .xlsx file.")
        return
      }
      if (next.size > MAX_FILE_BYTES) {
        setFile(next)
        setError("The file is too large (maximum 5 MB).")
        return
      }
    }

    setFile(next)
    setError("")
  }

  async function handleDownloadTemplate() {
    if (downloadingTemplate) return
    setDownloadingTemplate(true)
    try {
      await downloadStudentImportTemplate()
    } catch (err) {
      toast({
        title: "Download failed",
        description: parseApiError(
          err,
          "Could not download the CSV template. Please try again.",
        ).message,
        variant: "error",
      })
    } finally {
      setDownloadingTemplate(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!file || uploading || error) return

    setUploading(true)
    setError("")

    try {
      const summary = await importStudents(file, isAdmin && allowDuplicates)
      setResult(summary)
      if (summary.imported > 0) {
        toast({
          title: "Students imported",
          description: `${summary.imported} student${summary.imported === 1 ? "" : "s"} registered successfully.`,
          variant: "success",
        })
        onImported?.()
      }
    } catch (err) {
      setError(
        parseApiError(err, "The file could not be imported. Please try again.").message,
      )
    } finally {
      setUploading(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileSpreadsheet className="size-5 text-primary" />
            Import students from a file
          </DialogTitle>
          <DialogDescription>
            Upload a CSV or Excel (.xlsx) file. Each row becomes a new student
            with an automatically generated admission number. Required columns:
            <code className="mx-1">full_name</code>,
            <code className="mx-1">admission_date</code>,
            <code className="mx-1">date_of_birth</code>.
          </DialogDescription>
        </DialogHeader>

        {!result && (
          <form onSubmit={handleSubmit} className="space-y-4">
            {error && (
              <Alert variant="destructive">
                <AlertCircle />
                <AlertTitle>Import failed</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}

            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault()
                handleFileChange(event.dataTransfer.files)
              }}
              className={cn(
                "flex w-full flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-8 text-center transition-colors",
                file
                  ? "border-primary/40 bg-primary/5"
                  : "border-border hover:border-primary/50 hover:bg-muted/50",
              )}
            >
              <FileSpreadsheet className="size-8 text-muted-foreground" />
              {file ? (
                <>
                  <p className="max-w-full truncate text-sm font-semibold text-foreground">
                    {file.name}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {(file.size / 1024).toFixed(1)} KB - click to choose a different file
                  </p>
                </>
              ) : (
                <>
                  <p className="text-sm font-medium text-foreground">
                    Click to choose a file, or drag it here
                  </p>
                  <p className="text-xs text-muted-foreground">
                    .csv, .xlsx or .xlsm · up to 5 MB · max 1000 rows
                  </p>
                </>
              )}
            </button>
            <input
              ref={inputRef}
              type="file"
              accept=".csv,.xlsx,.xlsm"
              className="hidden"
              onChange={(event) => handleFileChange(event.target.files)}
            />

            <button
              type="button"
              onClick={() => void handleDownloadTemplate()}
              disabled={downloadingTemplate}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-primary underline-offset-4 hover:underline disabled:pointer-events-none disabled:opacity-60"
            >
              {downloadingTemplate ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Download className="size-3.5" />
              )}
              {downloadingTemplate
                ? "Downloading template…"
                : "Download the CSV template"}
            </button>

            {isAdmin && (
              <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-border p-3 transition-colors hover:bg-muted/40">
                <input
                  type="checkbox"
                  className="mt-1 size-4 accent-[#16324f]"
                  checked={allowDuplicates}
                  onChange={(event) => setAllowDuplicates(event.target.checked)}
                  disabled={uploading}
                />
                <span>
                  <span className="block text-sm font-medium text-foreground">
                    Allow potential duplicates
                  </span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    Import rows even when a student with the same name and date
                    of birth already exists. Off by default.
                  </span>
                </span>
              </label>
            )}

            <DialogFooter className="gap-2 sm:gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => handleOpenChange(false)}
                disabled={uploading}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={!file || uploading || Boolean(error)}>
                {uploading ? <Loader2 className="animate-spin" /> : <Upload />}
                {uploading ? "Importing…" : "Import students"}
              </Button>
            </DialogFooter>
          </form>
        )}

        {result && (
          <div className="space-y-4">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-center dark:border-emerald-900 dark:bg-emerald-950/40">
                <p className="text-2xl font-bold text-emerald-700 dark:text-emerald-400">
                  {result.imported}
                </p>
                <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700/80 dark:text-emerald-400/80">
                  Imported
                </p>
              </div>
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-center dark:border-amber-900 dark:bg-amber-950/40">
                <p className="text-2xl font-bold text-amber-700 dark:text-amber-400">
                  {result.skipped_duplicates}
                </p>
                <p className="text-[11px] font-semibold uppercase tracking-wider text-amber-700/80 dark:text-amber-400/80">
                  Duplicates
                </p>
              </div>
              <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-center dark:border-red-900 dark:bg-red-950/40">
                <p className="text-2xl font-bold text-red-700 dark:text-red-400">
                  {result.failed}
                </p>
                <p className="text-[11px] font-semibold uppercase tracking-wider text-red-700/80 dark:text-red-400/80">
                  Failed
                </p>
              </div>
            </div>

            {result.imported > 0 && (
              <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
                <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                <span>
                  {result.imported} student{result.imported === 1 ? "" : "s"} registered
                  (admission numbers{" "}
                  {result.rows
                    .slice(0, 3)
                    .map((row) => row.admission_number)
                    .join(", ")}
                  {result.rows.length > 3 ? ", …" : ""}).
                </span>
              </div>
            )}

            {result.duplicates.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/40">
                <p className="flex items-center gap-2 border-b border-amber-200 p-3 text-xs font-semibold uppercase tracking-wider text-amber-800 dark:border-amber-900 dark:text-amber-300">
                  <CircleAlert className="size-4" /> Skipped as potential duplicates
                </p>
                <ul className="max-h-36 divide-y divide-amber-200/70 overflow-y-auto text-xs dark:divide-amber-900/60">
                  {result.duplicates.map((item) => (
                    <li key={`d-${item.row}`} className="flex items-baseline justify-between gap-3 p-2.5 text-amber-900 dark:text-amber-200">
                      <span className="min-w-0 truncate font-medium">
                        Row {item.row}: {item.full_name}
                      </span>
                      <span className="shrink-0 text-[11px]">{item.message}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {result.errors.length > 0 && (
              <div className="rounded-xl border border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/40">
                <p className="flex items-center gap-2 border-b border-red-200 p-3 text-xs font-semibold uppercase tracking-wider text-red-800 dark:border-red-900 dark:text-red-300">
                  <AlertCircle className="size-4" /> Rows with errors
                </p>
                <ul className="max-h-36 divide-y divide-red-200/70 overflow-y-auto text-xs dark:divide-red-900/60">
                  {result.errors.map((item) => (
                    <li key={`e-${item.row}`} className="flex items-baseline justify-between gap-3 p-2.5 text-red-900 dark:text-red-200">
                      <span className="shrink-0 font-medium">Row {item.row}</span>
                      <span className="min-w-0 text-right">{item.message}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <DialogFooter className="gap-2 sm:gap-2">
              <Button type="button" variant="outline" onClick={reset}>
                Import another file
              </Button>
              <Button type="button" onClick={() => handleOpenChange(false)}>
                <X />
                Done
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

export default StudentImportDialog

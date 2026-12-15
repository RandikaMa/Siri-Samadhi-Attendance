import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import {
  AlertCircle,
  ArrowLeft,
  Pencil,
  RefreshCw,
  Trash2,
} from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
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
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useToast } from "@/components/ui/toast"
import { useAuth } from "@/context/auth-context"
import { deleteStudent, parseApiError } from "@/api"
import { useStudent } from "@/hooks/use-student"
import {
  formatDate,
  formatDateTime,
  getInitials,
  titleCase,
} from "@/lib/format"

type DetailItemProps = {
  label: string
  value: string | null | undefined
  fullWidth?: boolean
}

function DetailItem({ label, value, fullWidth = false }: DetailItemProps) {
  return (
    <div className={fullWidth ? "sm:col-span-2" : undefined}>
      <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {label}
      </dt>
      <dd className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">
        {value?.trim() ? value : "-"}
      </dd>
    </div>
  )
}

export default function StudentDetails() {
  const { id } = useParams<{ id: string }>()
  const studentId = id ? Number(id) : null
  const navigate = useNavigate()
  const { toast } = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === "admin"
  const { student, loading, error, reload } = useStudent(studentId)

  const [confirmOpen, setConfirmOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  async function handleDelete() {
    if (!student || deleting) return

    setDeleting(true)
    try {
      await deleteStudent(student.id)
      setConfirmOpen(false)
      toast({
        title: "Student deleted",
        description: `${student.full_name} (${student.admission_number}) was removed from the active student list.`,
        variant: "success",
      })
      navigate("/students")
    } catch (err) {
      setDeleting(false)
      toast({
        title: "Could not delete student",
        description: parseApiError(
          err,
          "Unable to delete the student record.",
        ).message,
        variant: "error",
      })
    }
  }

  return (
    <DashboardLayout
      title="Student Details"
      description={
        student
          ? `${student.full_name} · ${student.admission_number}`
          : "View a student's complete profile."
      }
      actions={
        <>
          <Button asChild variant="outline" className="h-9 px-3">
            <Link to="/students">
              <ArrowLeft />
              Back
            </Link>
          </Button>
          {student && (
            <>
              <Button asChild className="h-9 px-3">
                <Link to={`/students/${student.id}/edit`}>
                  <Pencil />
                  Edit
                </Link>
              </Button>
              {isAdmin && (
                <Button
                  type="button"
                  variant="destructive"
                  className="h-9 px-3"
                  onClick={() => setConfirmOpen(true)}
                >
                  <Trash2 />
                  Delete
                </Button>
              )}
            </>
          )}
        </>
      }
    >
      {loading && (
        <div className="space-y-6">
          <Skeleton className="h-28 w-full rounded-xl" />
          <div className="grid gap-6 md:grid-cols-2">
            <Skeleton className="h-48 w-full rounded-xl" />
            <Skeleton className="h-48 w-full rounded-xl" />
          </div>
        </div>
      )}

      {!loading && (error || !student) && (
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>Unable to load student</AlertTitle>
          <AlertDescription>
            <p>{error || "Student not found."}</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-3"
              onClick={reload}
            >
              <RefreshCw />
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {!loading && student && (
        <div className="space-y-6">
          <Card>
            <CardContent>
              <div className="flex flex-wrap items-center gap-4 pt-1">
                <div className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-[#e3c15c] to-[#a8842a] text-xl font-bold text-[#0e2438] shadow-md">
                  {getInitials(student.full_name)}
                </div>
                <div className="min-w-0 flex-1">
                  <h2 className="text-2xl font-bold text-foreground">
                    {student.full_name}
                  </h2>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <Badge>{student.admission_number}</Badge>
                    <Badge variant="secondary" className="capitalize">
                      Admitted {formatDate(student.admission_date)}
                    </Badge>
                    {student.gender && (
                      <Badge variant="outline" className="capitalize">
                        {student.gender}
                      </Badge>
                    )}
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <Card>
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Basic Information
                </h3>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <DetailItem label="Full name" value={student.full_name} />
                  <DetailItem
                    label="Gender"
                    value={student.gender ? titleCase(student.gender) : null}
                  />
                  <DetailItem
                    label="Date of birth"
                    value={formatDate(student.date_of_birth)}
                  />
                </dl>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Admission Information
                </h3>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <DetailItem
                    label="Admission number"
                    value={student.admission_number}
                  />
                  <DetailItem
                    label="Date of admission"
                    value={formatDate(student.admission_date)}
                  />
                </dl>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Contact Information
                </h3>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <DetailItem
                    label="Address"
                    value={student.address}
                    fullWidth
                  />
                  <DetailItem
                    label="Telephone number"
                    value={student.telephone_number}
                  />
                  <DetailItem label="Email address" value={student.email} />
                </dl>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Parent / Guardian Information
                </h3>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <DetailItem
                    label="Parent / guardian name"
                    value={student.guardian_name}
                  />
                  <DetailItem
                    label="Parent / guardian contact"
                    value={student.guardian_contact}
                  />
                </dl>
              </CardContent>
            </Card>

            <Card className="md:col-span-2">
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Additional Information
                </h3>
                <p className="whitespace-pre-wrap break-words text-sm text-foreground">
                  {student.additional_information?.trim() ||
                    "No additional information recorded."}
                </p>
              </CardContent>
            </Card>

            <Card className="md:col-span-2">
              <CardContent className="space-y-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  Record Information
                </h3>
                <dl className="grid gap-4 sm:grid-cols-3">
                  <DetailItem label="Record ID" value={String(student.id)} />
                  <DetailItem
                    label="Created"
                    value={formatDateTime(student.created_at)}
                  />
                  <DetailItem
                    label="Last updated"
                    value={formatDateTime(student.updated_at)}
                  />
                </dl>
              </CardContent>
            </Card>
          </div>
        </div>
      )}

      <AlertDialog
        open={confirmOpen}
        onOpenChange={(open) => {
          if (!deleting) setConfirmOpen(open)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogMedia className="text-destructive">
              <Trash2 />
            </AlertDialogMedia>
            <AlertDialogTitle>Delete student record?</AlertDialogTitle>
            <AlertDialogDescription>
              {student
                ? `This will remove ${student.full_name} (${student.admission_number}) from the active student list. The record is soft-deleted and retained for audit purposes.`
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
              {deleting ? "Deleting..." : "Delete student"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </DashboardLayout>
  )
}

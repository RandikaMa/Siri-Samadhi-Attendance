import { Link, useParams } from "react-router-dom"
import { AlertCircle, ArrowLeft, RefreshCw } from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
import { StudentForm } from "@/components/students/StudentForm"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useStudent } from "@/hooks/use-student"

export default function StudentEdit() {
  const { id } = useParams<{ id: string }>()
  const studentId = id ? Number(id) : null
  const { student, loading, error, reload } = useStudent(studentId)

  const backTarget = student ? `/students/${student.id}` : "/students"

  return (
    <DashboardLayout
      title="Edit Student"
      description={
        student
          ? `Update the record for ${student.full_name} (${student.admission_number}).`
          : "Update an existing student record."
      }
      actions={
        <Button asChild variant="outline" className="h-9 px-3">
          <Link to={backTarget}>
            <ArrowLeft />
            Back
          </Link>
        </Button>
      }
    >
      <div className="mx-auto w-full max-w-4xl">
        {loading && (
          <div className="space-y-4">
            <Skeleton className="h-52 w-full rounded-xl" />
            <Skeleton className="h-36 w-full rounded-xl" />
            <Skeleton className="h-36 w-full rounded-xl" />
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
          <StudentForm mode="edit" student={student} />
        )}
      </div>
    </DashboardLayout>
  )
}

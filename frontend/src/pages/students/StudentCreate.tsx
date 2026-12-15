import { Link } from "react-router-dom"
import { ArrowLeft } from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
import { StudentForm } from "@/components/students/StudentForm"
import { Button } from "@/components/ui/button"

export default function StudentCreate() {
  return (
    <DashboardLayout
      title="Add Student"
      description="Register a new student and generate their admission number."
      actions={
        <Button asChild variant="outline" className="h-9 px-3">
          <Link to="/students">
            <ArrowLeft />
            Back to students
          </Link>
        </Button>
      }
    >
      <div className="mx-auto w-full max-w-4xl">
        <StudentForm mode="create" />
      </div>
    </DashboardLayout>
  )
}

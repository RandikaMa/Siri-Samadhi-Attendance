import { useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  AlertCircle,
  CalendarDays,
  Loader2,
  Save,
  UserPlus,
} from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DateInput } from "@/components/ui/date-input"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { useToast } from "@/components/ui/toast"
import { useAuth } from "@/context/auth-context"
import {
  checkStudentDuplicate,
  createStudent,
  parseApiError,
  updateStudent,
  type Student,
  type StudentDuplicateMatch,
  type StudentPayload,
} from "@/api"
import {
  formatDate,
  isValidDateInput,
  todayInputValue,
} from "@/lib/format"

type StudentFormMode = "create" | "edit"

type StudentFormProps = {
  mode: StudentFormMode
  student?: Student
}

type StudentFormValues = {
  full_name: string
  admission_date: string
  date_of_birth: string
  address: string
  telephone_number: string
  email: string
  gender: string
  guardian_name: string
  guardian_contact: string
  additional_information: string
}

type FormErrors = Partial<Record<keyof StudentFormValues, string>>

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function initialValues(student?: Student): StudentFormValues {
  return {
    full_name: student?.full_name ?? "",
    admission_date: student?.admission_date ?? todayInputValue(),
    date_of_birth: student?.date_of_birth ?? "",
    address: student?.address ?? "",
    telephone_number: student?.telephone_number ?? "",
    email: student?.email ?? "",
    gender: student?.gender ?? "",
    guardian_name: student?.guardian_name ?? "",
    guardian_contact: student?.guardian_contact ?? "",
    additional_information: student?.additional_information ?? "",
  }
}

function validate(values: StudentFormValues): FormErrors {
  const errors: FormErrors = {}

  if (!values.full_name.trim()) {
    errors.full_name = "Full name is required."
  }

  if (!values.admission_date) {
    errors.admission_date = "Date of admission is required."
  } else if (!isValidDateInput(values.admission_date)) {
    errors.admission_date = "Enter a valid date in YYYY-MM-DD format."
  }

  if (!values.date_of_birth) {
    errors.date_of_birth = "Date of birth is required."
  } else if (!isValidDateInput(values.date_of_birth)) {
    errors.date_of_birth = "Enter a valid date in YYYY-MM-DD format."
  } else if (values.date_of_birth > todayInputValue()) {
    errors.date_of_birth = "Date of birth cannot be in the future."
  }

  if (values.email.trim() && !EMAIL_PATTERN.test(values.email.trim())) {
    errors.email = "Enter a valid email address."
  }

  return errors
}

function buildPayload(
  values: StudentFormValues,
  confirmDuplicate: boolean,
): StudentPayload {
  return {
    full_name: values.full_name.trim(),
    admission_date: values.admission_date,
    date_of_birth: values.date_of_birth,
    address: values.address.trim() || null,
    telephone_number: values.telephone_number.trim() || null,
    email: values.email.trim() || null,
    gender: values.gender || null,
    guardian_name: values.guardian_name.trim() || null,
    guardian_contact: values.guardian_contact.trim() || null,
    additional_information: values.additional_information.trim() || null,
    confirm_duplicate: confirmDuplicate,
  }
}

export function StudentForm({ mode, student }: StudentFormProps) {
  const navigate = useNavigate()
  const { toast } = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === "admin"

  const [values, setValues] = useState<StudentFormValues>(() =>
    initialValues(student),
  )
  const [errors, setErrors] = useState<FormErrors>({})
  const [formError, setFormError] = useState("")
  const [phase, setPhase] = useState<"idle" | "checking" | "saving">("idle")
  const [duplicateMessage, setDuplicateMessage] = useState("")
  const [duplicateMatches, setDuplicateMatches] = useState<
    StudentDuplicateMatch[] | null
  >(null)

  const busy = phase !== "idle"
  const isEdit = mode === "edit"
  const cancelTarget = isEdit && student ? `/students/${student.id}` : "/students"

  function updateField<K extends keyof StudentFormValues>(
    field: K,
    value: StudentFormValues[K],
  ) {
    setValues((current) => ({ ...current, [field]: value }))
    setErrors((current) => ({ ...current, [field]: undefined }))
    setFormError("")
  }

  function handleSaveError(error: unknown) {
    const parsed = parseApiError(
      error,
      "Unable to save the student. Please try again.",
    )

    if (parsed.code === "potential_duplicate" && parsed.matches?.length) {
      setDuplicateMessage(parsed.message)
      setDuplicateMatches(parsed.matches)
      return
    }

    setFormError(parsed.message)
    toast({
      title: "Could not save student",
      description: parsed.message,
      variant: "error",
    })
  }

  async function persist(confirmDuplicate: boolean) {
    const payload = buildPayload(values, confirmDuplicate)
    const saved = isEdit && student
      ? await updateStudent(student.id, payload)
      : await createStudent(payload)

    toast({
      title: isEdit ? "Student updated" : "Student registered",
      description: `${saved.full_name} · ${saved.admission_number}`,
      variant: "success",
    })

    setDuplicateMatches(null)
    navigate(`/students/${saved.id}`)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return

    const validationErrors = validate(values)
    setErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) {
      return
    }

    setFormError("")
    setPhase("checking")

    try {
      const duplicate = await checkStudentDuplicate(
        values.full_name.trim(),
        values.date_of_birth,
        student?.id,
      )

      if (duplicate.is_duplicate) {
        setDuplicateMessage(
          duplicate.message ??
            "A student with the same name and date of birth already exists.",
        )
        setDuplicateMatches(duplicate.matches)
        setPhase("idle")
        return
      }

      setPhase("saving")
      await persist(false)
    } catch (error) {
      handleSaveError(error)
      setPhase("idle")
    }
  }

  async function handleProceed() {
    if (busy) return
    setPhase("saving")
    try {
      await persist(true)
    } catch (error) {
      handleSaveError(error)
      setPhase("idle")
    }
  }

  const submitLabel = isEdit ? "Save changes" : "Register student"

  return (
    <>
      <form onSubmit={handleSubmit} className="space-y-6" noValidate>
        {formError && (
          <Alert variant="destructive">
            <AlertCircle />
            <AlertTitle>Unable to save student</AlertTitle>
            <AlertDescription>{formError}</AlertDescription>
          </Alert>
        )}

        <Card>
          <CardHeader>
            <CardTitle>Basic Information</CardTitle>
            <CardDescription>
              The student's personal details. Fields marked * are required.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-5 md:grid-cols-2">
            <div className="grid gap-2 md:col-span-2">
              <Label htmlFor="full_name">Full name *</Label>
              <Input
                id="full_name"
                className="h-10"
                value={values.full_name}
                onChange={(event) =>
                  updateField("full_name", event.target.value)
                }
                placeholder="Enter the student's full name"
                aria-invalid={Boolean(errors.full_name)}
                disabled={busy}
                autoComplete="name"
              />
              {errors.full_name && (
                <p className="text-xs text-destructive">{errors.full_name}</p>
              )}
            </div>

            <div className="grid gap-2">
              <Label htmlFor="date_of_birth">Date of birth *</Label>
              <DateInput
                id="date_of_birth"
                className="h-10"
                value={values.date_of_birth}
                max={todayInputValue()}
                onChange={(value) => updateField("date_of_birth", value)}
                aria-invalid={Boolean(errors.date_of_birth)}
                disabled={busy}
              />
              {errors.date_of_birth && (
                <p className="text-xs text-destructive">
                  {errors.date_of_birth}
                </p>
              )}
            </div>

            <div className="grid gap-2">
              <Label htmlFor="gender">Gender</Label>
              <Select
                value={values.gender || "unspecified"}
                onValueChange={(value) =>
                  updateField("gender", value === "unspecified" ? "" : value)
                }
                disabled={busy}
              >
                <SelectTrigger id="gender" className="h-10 w-full">
                  <SelectValue placeholder="Select gender" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="unspecified">Not specified</SelectItem>
                  <SelectItem value="male">Male</SelectItem>
                  <SelectItem value="female">Female</SelectItem>
                  <SelectItem value="other">Other</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Admission Information</CardTitle>
            <CardDescription>
              Admission numbers are generated automatically and cannot be
              edited.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-5 md:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="admission_number">Admission number</Label>
              <Input
                id="admission_number"
                className="h-10 bg-muted/40"
                value={
                  isEdit && student
                    ? student.admission_number
                    : "Generated automatically after saving"
                }
                readOnly
                disabled
              />
            </div>

            <div className="grid gap-2">
              <Label htmlFor="admission_date">Date of admission *</Label>
              <DateInput
                id="admission_date"
                className="h-10"
                value={values.admission_date}
                onChange={(value) => updateField("admission_date", value)}
                aria-invalid={Boolean(errors.admission_date)}
                disabled={busy}
              />
              {errors.admission_date && (
                <p className="text-xs text-destructive">
                  {errors.admission_date}
                </p>
              )}
              {isEdit && (
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CalendarDays className="size-3.5" />
                  The admission number stays with the student even if this date
                  changes.
                </p>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Contact Information</CardTitle>
            <CardDescription>
              Optional contact details for the student.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-5 md:grid-cols-2">
            <div className="grid gap-2 md:col-span-2">
              <Label htmlFor="address">Address</Label>
              <Textarea
                id="address"
                value={values.address}
                onChange={(event) =>
                  updateField("address", event.target.value)
                }
                placeholder="Enter the student's address"
                disabled={busy}
                rows={3}
              />
            </div>

            <div className="grid gap-2">
              <Label htmlFor="telephone_number">Telephone number</Label>
              <Input
                id="telephone_number"
                className="h-10"
                value={values.telephone_number}
                onChange={(event) =>
                  updateField("telephone_number", event.target.value)
                }
                placeholder="e.g. 0771234567"
                disabled={busy}
                autoComplete="tel"
              />
            </div>

            <div className="grid gap-2">
              <Label htmlFor="email">Email address</Label>
              <Input
                id="email"
                type="email"
                className="h-10"
                value={values.email}
                onChange={(event) => updateField("email", event.target.value)}
                placeholder="e.g. student@example.com"
                aria-invalid={Boolean(errors.email)}
                disabled={busy}
                autoComplete="email"
              />
              {errors.email && (
                <p className="text-xs text-destructive">{errors.email}</p>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Parent / Guardian Information</CardTitle>
            <CardDescription>
              Contact details for the student's parent or guardian.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-5 md:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="guardian_name">Parent / guardian name</Label>
              <Input
                id="guardian_name"
                className="h-10"
                value={values.guardian_name}
                onChange={(event) =>
                  updateField("guardian_name", event.target.value)
                }
                placeholder="Enter parent or guardian name"
                disabled={busy}
              />
            </div>

            <div className="grid gap-2">
              <Label htmlFor="guardian_contact">Parent / guardian contact</Label>
              <Input
                id="guardian_contact"
                className="h-10"
                value={values.guardian_contact}
                onChange={(event) =>
                  updateField("guardian_contact", event.target.value)
                }
                placeholder="Enter parent or guardian contact number"
                disabled={busy}
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Additional Information</CardTitle>
            <CardDescription>
              Any other notes that should be recorded for this student.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2">
              <Label htmlFor="additional_information">
                Additional information
              </Label>
              <Textarea
                id="additional_information"
                value={values.additional_information}
                onChange={(event) =>
                  updateField("additional_information", event.target.value)
                }
                placeholder="Add any relevant notes"
                disabled={busy}
                rows={4}
              />
            </div>
          </CardContent>
        </Card>

        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            size="lg"
            className="h-10 px-5"
            onClick={() => navigate(cancelTarget)}
            disabled={busy}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            size="lg"
            className="h-10 px-5"
            disabled={busy}
          >
            {busy ? (
              <Loader2 className="animate-spin" />
            ) : isEdit ? (
              <Save />
            ) : (
              <UserPlus />
            )}
            {phase === "checking"
              ? "Checking for duplicates..."
              : phase === "saving"
                ? isEdit
                  ? "Saving..."
                  : "Registering..."
                : submitLabel}
          </Button>
        </div>
      </form>

      <Dialog
        open={duplicateMatches !== null}
        onOpenChange={(open) => {
          if (!open) setDuplicateMatches(null)
        }}
      >
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Potential duplicate student</DialogTitle>
            <DialogDescription>
              {duplicateMessage}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3">
            {(duplicateMatches ?? []).map((match) => (
              <div
                key={match.id}
                className="rounded-lg border p-3 text-left"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-medium text-foreground">
                      {match.full_name}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      DOB: {formatDate(match.date_of_birth)} · Admitted:{" "}
                      {formatDate(match.admission_date)}
                    </p>
                  </div>
                  <Badge variant="outline">{match.admission_number}</Badge>
                </div>
                <div className="mt-2 flex items-center justify-between gap-3">
                  <p className="min-w-0 truncate text-xs text-muted-foreground">
                    {[match.telephone_number, match.email]
                      .filter(Boolean)
                      .join(" · ") || "No contact details"}
                  </p>
                  <Button asChild variant="outline" size="sm">
                    <Link
                      to={`/students/${match.id}`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      View record
                    </Link>
                  </Button>
                </div>
              </div>
            ))}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setDuplicateMatches(null)}
              disabled={busy}
            >
              Cancel
            </Button>
            {isAdmin ? (
              <Button
                type="button"
                onClick={handleProceed}
                disabled={busy}
              >
                {busy && <Loader2 className="animate-spin" />}
                {busy ? "Registering..." : "Proceed anyway"}
              </Button>
            ) : (
              <p className="self-center text-xs text-muted-foreground">
                Only an administrator can register a potential duplicate.
              </p>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export default StudentForm

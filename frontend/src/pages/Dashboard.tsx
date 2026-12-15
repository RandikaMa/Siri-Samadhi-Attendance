import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  CalendarCheck,
  ClipboardList,
  GraduationCap,
  RefreshCw,
  Users,
  UserPlus,
} from "lucide-react";

import { useAuth } from "@/context/auth-context";
import { getStudentSummary, parseApiError, type StudentSummary } from "@/api";
import heroImage from "@/assets/bg.png";
import { DashboardLayout } from "@/components/DashboardLayout";
import { StudentAvatar } from "@/components/StudentAvatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDate } from "@/lib/format";

const CURRENT_YEAR = new Date().getFullYear();

export default function Dashboard() {
  const { user } = useAuth();

  const [summary, setSummary] = useState<StudentSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    setLoading(true);
    setError("");

    getStudentSummary(CURRENT_YEAR, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setSummary(result);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            parseApiError(err, "Unable to load dashboard data.").message,
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [refreshKey]);

  const totalStudents = summary?.total_students ?? null;
  const thisYearTotal = summary?.admitted_this_year ?? null;
  const recent = summary?.recent ?? [];
  const hasStudents = (summary?.total_students ?? 0) > 0;

  return (
    <DashboardLayout
      title="Dashboard"
      description="Admissions overview for Siri Samadhi Dhamma School"
      actions={
        <Button asChild size="sm" className="px-3">
          <Link to="/students/new">
            <UserPlus />
            Add Student
          </Link>
        </Button>
      }
    >
      {error && (
        <div className="card-elevated flex flex-col items-center gap-4 rounded-2xl bg-card p-10 text-center">
          <AlertCircle className="size-9 text-destructive" />
          <div>
            <p className="font-semibold text-foreground">
              Unable to load dashboard
            </p>
            <p className="mt-1 text-sm text-muted-foreground">{error}</p>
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
      )}

      {!error && (
        <div className="space-y-6">
          {/* Hero */}
          <section className="relative overflow-hidden rounded-3xl ring-1 ring-foreground/10 card-elevated">
            <img
              src={heroImage}
              alt=""
              aria-hidden
              className="absolute inset-0 h-full w-full object-cover object-[74%_center]"
            />
            <div
              className="absolute inset-0"
              style={{
                background:
                  "linear-gradient(96deg, #0e2438 0%, rgba(14,36,56,0.97) 34%, rgba(14,36,56,0.85) 62%, rgba(14,36,56,0.65) 100%)",
              }}
            />
            <div className="relative flex min-h-65 flex-col justify-between gap-8 p-6 sm:p-8 lg:min-h-75">
              <div className="max-w-md">
                <p className="eyebrow">Siri Samadhi Dhamma School · Kandy</p>
                <h2 className="mt-2 text-3xl font-bold leading-[1.08] tracking-tight text-white sm:text-4xl">
                  Welcome back.
                </h2>
                <p className="mt-2 truncate text-xs font-medium text-white/70 sm:text-sm">
                  {user?.email}
                </p>
              </div>

              {/* Glass stat strip */}
              <div className="grid grid-cols-1 gap-5 sm:grid-cols-3">
                <div className="rounded-2xl border border-white/15 bg-white/[0.08] p-4 backdrop-blur-md">
                  <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-[#e3c15c]">
                    <Users className="size-3.5" />
                    On record
                  </div>
                  {loading ? (
                    <Skeleton className="mt-2 h-8 w-16 bg-white/15" />
                  ) : (
                    <p className="mt-1.5 text-3xl font-bold text-white">
                      {totalStudents}
                    </p>
                  )}
                </div>

                <div className="rounded-2xl border border-white/15 bg-white/[0.08] p-4 backdrop-blur-md">
                  <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-[#e3c15c]">
                    <GraduationCap className="size-3.5" />
                    Admitted {CURRENT_YEAR}
                  </div>
                  {loading ? (
                    <Skeleton className="mt-2 h-8 w-16 bg-white/15" />
                  ) : (
                    <p className="mt-1.5 text-3xl font-bold text-white">
                      {thisYearTotal}
                    </p>
                  )}
                </div>

                <div className="rounded-2xl border border-white/15 bg-white/[0.08] p-4 backdrop-blur-md">
                  <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-[#e3c15c]">
                    <CalendarCheck className="size-3.5" />
                    Latest admission
                  </div>
                  {loading ? (
                    <Skeleton className="mt-2 h-8 w-24 bg-white/15" />
                  ) : summary?.latest_admission_number ? (
                    <p className="mt-1.5 font-mono text-2xl font-bold tracking-tight text-white">
                      {summary.latest_admission_number}
                    </p>
                  ) : (
                    <p className="mt-1.5 text-sm font-medium text-white/60">
                      -
                    </p>
                  )}
                </div>
              </div>
            </div>
          </section>

          {/* Body grid */}
          <div className="grid gap-5 lg:grid-cols-3 items-stretch">
            {/* Recent admissions */}
            <div className="overflow-hidden rounded-2xl bg-card ring-1 ring-foreground/10 lg:col-span-2 card-elevated">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
                <div>
                  <h3 className="font-heading text-base font-semibold text-foreground">
                    Recent admissions
                  </h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    The five most recently registered students.
                  </p>
                </div>
                <Button asChild variant="outline" size="sm">
                  <Link to="/students">
                    View all
                    <ArrowRight />
                  </Link>
                </Button>
              </div>

              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="text-[11px] uppercase tracking-wider">
                      Student
                    </TableHead>
                    <TableHead className="text-[11px] uppercase tracking-wider">
                      Admission No.
                    </TableHead>
                    <TableHead className="text-[11px] uppercase tracking-wider">
                      Admitted
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {loading &&
                    Array.from({ length: 5 }).map((_, index) => (
                      <TableRow key={`skeleton-${index}`}>
                        <TableCell colSpan={3}>
                          <Skeleton className="h-10 w-full" />
                        </TableCell>
                      </TableRow>
                    ))}

                  {!loading && !hasStudents && (
                    <TableRow>
                      <TableCell colSpan={3} className="py-14">
                        <div className="flex flex-col items-center gap-4 text-center">
                          <div className="flex size-14 items-center justify-center rounded-full bg-accent text-accent-foreground">
                            <Users className="size-6" />
                          </div>
                          <div>
                            <p className="font-semibold text-foreground">
                              No students registered yet
                            </p>
                            <p className="mt-1 text-sm text-muted-foreground">
                              Register the first student to populate the
                              dashboard.
                            </p>
                          </div>
                          <Button asChild size="sm">
                            <Link to="/students/new">
                              <UserPlus />
                              Add Student
                            </Link>
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  )}

                  {!loading &&
                    recent.map((student) => (
                      <TableRow key={student.id}>
                        <TableCell>
                          <Link
                            to={`/students/${student.id}`}
                            className="flex items-center gap-3 rounded-lg py-1"
                          >
                            <StudentAvatar name={student.full_name} size="sm" />
                            <span className="min-w-0">
                              <span className="block truncate font-medium text-foreground underline-offset-4 hover:text-primary hover:underline">
                                {student.full_name}
                              </span>
                              <span className="block text-[11px] text-muted-foreground">
                                DOB {formatDate(student.date_of_birth)}
                              </span>
                            </span>
                          </Link>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant="outline"
                            className="border-accent-foreground/20 bg-accent/40 font-mono text-[10px]"
                          >
                            {student.admission_number}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {formatDate(student.admission_date)}
                        </TableCell>
                      </TableRow>
                    ))}
                </TableBody>
              </Table>
            </div>

            {/* Quick actions */}
            <Card className="card-elevated h-full">
              <CardContent className="flex h-full flex-col gap-2">
                <p className="px-1 text-[11px] font-bold uppercase tracking-[0.2em] text-muted-foreground">
                  Quick actions
                </p>

                <Link
                  to="/students/new"
                  className="group flex items-center gap-3 rounded-2xl border border-border p-4 transition-all hover:border-[#c9a227]/60 hover:bg-[#f7f4e8] dark:hover:bg-[#1a2436]"
                >
                  <div className="flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-[#214266] to-[#0e2438] text-[#e3c15c] transition-transform group-hover:scale-105">
                    <UserPlus className="size-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-foreground">
                      Register a student
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Generate an admission number automatically
                    </p>
                  </div>
                  <ArrowUpRight className="size-4 text-muted-foreground transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[#a8842a]" />
                </Link>

                <Link
                  to="/students"
                  className="group flex items-center gap-3 rounded-2xl border border-border p-4 transition-all hover:border-[#c9a227]/60 hover:bg-[#f7f4e8] dark:hover:bg-[#1a2436]"
                >
                  <div className="flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-[#c9a227] to-[#a8842a] text-[#0e2438] transition-transform group-hover:scale-105">
                    <GraduationCap className="size-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-foreground">
                      Browse students
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Search, filter and manage records
                    </p>
                  </div>
                  <ArrowUpRight className="size-4 text-muted-foreground transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[#a8842a]" />
                </Link>

                <Link
                  to="/attendance"
                  className="group flex items-center gap-3 rounded-2xl border border-dashed border-border p-4 transition-all hover:border-[#c9a227]/60 hover:bg-[#f7f4e8] dark:hover:bg-[#1a2436]"
                >
                  <div className="flex size-11 items-center justify-center rounded-xl border border-border bg-muted text-muted-foreground transition-transform group-hover:scale-105">
                    <ClipboardList className="size-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-foreground">
                      Attendance
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Coming in a future release
                    </p>
                  </div>
                  <ArrowUpRight className="size-4 text-muted-foreground transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[#a8842a]" />
                </Link>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </DashboardLayout>
  );
}

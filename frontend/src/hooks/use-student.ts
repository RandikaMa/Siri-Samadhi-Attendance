import { useCallback, useEffect, useState } from "react"

import { getStudent, parseApiError, type Student } from "@/api"

type StudentState = {
  student: Student | null
  loading: boolean
  error: string
  id: number | null
}

export function useStudent(studentId: number | null) {
  const [state, setState] = useState<StudentState>({
    student: null,
    loading: true,
    error: "",
    id: null,
  })
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const validId =
      studentId !== null && Number.isInteger(studentId) && studentId > 0

    if (!validId) {
      setState({
        student: null,
        loading: false,
        error: "Invalid student reference.",
        id: studentId,
      })
      return
    }

    const controller = new AbortController()

    setState((current) => ({
      student: current.id === studentId ? current.student : null,
      loading: true,
      error: "",
      id: studentId,
    }))

    getStudent(studentId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({
            student: data,
            loading: false,
            error: "",
            id: studentId,
          })
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            student: null,
            loading: false,
            error: parseApiError(err, "Unable to load the student record.").message,
            id: studentId,
          })
        }
      })

    return () => {
      controller.abort()
    }
  }, [studentId, refreshKey])

  const reload = useCallback(() => {
    setRefreshKey((key) => key + 1)
  }, [])

  // When the route id changes, avoid returning the previous student for a
  // single render before the effect starts the new request.
  const isStale = state.id !== studentId

  return {
    student: isStale ? null : state.student,
    loading: isStale ? true : state.loading,
    error: isStale ? "" : state.error,
    reload,
  }
}

import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { healthCheck, logout } from '../api'

export default function Dashboard() {
    const [status, setStatus] = useState('checking…')
    const navigate = useNavigate()

    useEffect(() => {
        healthCheck()
            .then((data) => setStatus(`backend ${data.status}`))
            .catch(() => setStatus('backend unreachable'))
    }, [])

    function handleLogout() {
        logout()
        navigate('/login', { replace: true })
    }

    return (
        <div className="app">
            <header className="app-header">
                <h1>Attendance System</h1>
                <button type="button" className="link" onClick={handleLogout}>
                    Log out
                </button>
            </header>

            <section className="panel">
                <h2>You are logged in</h2>
                <p>API connection: {status}</p>
            </section>
        </div>
    )
}
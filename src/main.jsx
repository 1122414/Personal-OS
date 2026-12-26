import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './theme.css'
import './styles.css'
import './workspace.css'
import './desk/desk.css'
import './desk/tools.css'

createRoot(document.getElementById('root')).render(<React.StrictMode><App /></React.StrictMode>)

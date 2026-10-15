import { render, screen } from '@testing-library/react'
import App from './App'

test('renders the app shell with Easy apply above Everything else', () => {
  render(<App />)
  expect(screen.getByRole('heading', { name: 'Internship Autopilot' })).toBeInTheDocument()
  const [easy, other] = screen.getAllByRole('heading', { level: 2 })
  expect(easy).toHaveTextContent('Easy apply')
  expect(other).toHaveTextContent('Everything else')
})

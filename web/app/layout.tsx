import type { Metadata } from 'next'
import './globals.css'
import { ThemeProvider } from 'next-themes'
import ThemeToggle from '@/components/ThemeToggle'
import Navbar from '@/components/Navbar'

export const metadata: Metadata = {
  title: 'Sistema Financeiro',
  description: 'Dashboard pessoal de gastos e investimentos',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR" suppressHydrationWarning>
      <body className="min-h-screen font-sans antialiased">
        <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
          <div className="max-w-[1200px] mx-auto px-4 py-6">
            <div className="flex justify-between items-center mb-8">
              <h1 className="text-xl font-bold">💰 Sistema Financeiro</h1>
              <ThemeToggle />
            </div>
            <Navbar />
            <main className="mt-6">{children}</main>
          </div>
        </ThemeProvider>
      </body>
    </html>
  )
}

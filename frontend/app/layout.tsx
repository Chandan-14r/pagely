import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Pagely — Dense PDF Generator',
  description:
    'Upload any document and reflow it into a densely-formatted, bold, print-optimized PDF at exactly the page count you choose.',
  keywords: ['PDF', 'document compression', 'print optimization', 'dense layout'],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      </head>
      <body>{children}</body>
    </html>
  );
}

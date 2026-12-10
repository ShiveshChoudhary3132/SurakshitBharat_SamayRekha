import "vis-timeline/styles/vis-timeline-graph2d.min.css";
import "./globals.css";

export const metadata = {
  title: "Samay-Rekha: evidence timeline",
  description: "Offline evidence timeline fusion with source traceability",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

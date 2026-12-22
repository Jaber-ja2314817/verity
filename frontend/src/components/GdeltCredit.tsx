/** GDELT's terms ask for this credit, with the link, wherever its data is used. */
export default function GdeltCredit({ className }: { className?: string }) {
  return (
    <a href="https://www.gdeltproject.org/" target="_blank" rel="noopener noreferrer" className={className}>
      News search by The GDELT Project
    </a>
  );
}

import { redirect } from "next/navigation";

export default function EarlyRadarRedirectPage() {
  redirect("/radar?stage=early");
}

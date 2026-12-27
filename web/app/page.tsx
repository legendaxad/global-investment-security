import { Hero } from "@/components/home/hero";
import { MarketSection } from "@/components/home/market-section";
import { AssistantSection, Capabilities, ChartSection, FinalCall, Principle, SecuritySection, SimulatorSection } from "@/components/home/sections";
import { PublicHeader } from "@/components/public-header";
import { registrationMode } from "@/lib/server/registration";
import { hasSessionCookie } from "@/lib/server/session";

export default async function LandingPage() {
  const loggedIn = await hasSessionCookie();
  // Open sign-up needs no invite, so "request access" is only offered otherwise.
  const offerAccessRequest = !loggedIn && (await registrationMode()) !== "open";
  return (
    <>
      <PublicHeader loggedIn={loggedIn} />
      <main id="main" className="flex-1 overflow-x-clip">
        <Hero loggedIn={loggedIn} offerAccessRequest={offerAccessRequest} />
        <MarketSection loggedIn={loggedIn} />
        <Principle />
        <Capabilities />
        <ChartSection />
        <SimulatorSection />
        <AssistantSection />
        <SecuritySection />
        <FinalCall loggedIn={loggedIn} />
      </main>
    </>
  );
}

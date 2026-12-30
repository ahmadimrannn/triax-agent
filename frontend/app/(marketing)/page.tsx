import { HeroSection } from "@/components/marketing/hero-section";
import { LandingSections } from "@/components/marketing/landing-sections";

export default function LandingPage() {
  return (
    <div className="landing-page">
      <HeroSection />
      <LandingSections />
    </div>
  );
}

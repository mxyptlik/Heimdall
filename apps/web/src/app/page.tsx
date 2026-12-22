import { HomeHero } from '@/components/home-hero';
import { HomeSections } from '@/components/home-sections';

export const metadata = {
  title: 'The right model for the work',
  alternates: { canonical: '/' },
};

export default function HomePage() {
  return (
    <HomeHero>
      <HomeSections />
    </HomeHero>
  );
}

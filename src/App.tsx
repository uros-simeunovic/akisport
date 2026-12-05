import { Header } from "@/components/header"
import { Hero } from "@/components/hero"
import { Production } from "@/components/production"
import { JerseyConfigurator } from "@/components/jersey-configurator"
import { ProductGallery } from "@/components/product-gallery"
import { SizeChart } from "@/components/size-chart"
import { ContactSection } from "@/components/contact-section"
import { Footer } from "@/components/footer"

export default function App() {
  return (
    <>
      <Header />
      <main id="glavni-sadrzaj" className="min-h-screen bg-background">
        <Hero />
        <Production />
        <JerseyConfigurator />
        <ProductGallery />
        <SizeChart />
        <ContactSection />
      </main>
      <Footer />
    </>
  )
}

import { useEffect } from "react";
import { Route, Routes, useLocation, useNavigationType } from "react-router-dom";
import Footer from "./components/Footer";
import Header from "./components/Header";
import Account from "./pages/Account";
import Admin from "./pages/Admin";
import Benchmark from "./pages/Benchmark";
import CheckPage from "./pages/CheckPage";
import Checkout from "./pages/Checkout";
import Developers from "./pages/Developers";
import ForgotPassword from "./pages/ForgotPassword";
import Home from "./pages/Home";
import HowItWorks from "./pages/HowItWorks";
import Login from "./pages/Login";
import NotFound from "./pages/NotFound";
import Pricing from "./pages/Pricing";
import ResetPassword from "./pages/ResetPassword";
import Signup from "./pages/Signup";
import VerifyEmail from "./pages/VerifyEmail";

/** BrowserRouter keeps the old scroll position on navigation; start new pages at the top. */
function ScrollToTop() {
  const { pathname } = useLocation();
  const navType = useNavigationType();
  useEffect(() => {
    if (navType !== "POP") window.scrollTo(0, 0); // back/forward: let the browser restore
  }, [pathname, navType]);
  return null;
}

export default function App() {
  return (
    <div className="flex min-h-screen flex-col sm:m-1.5 sm:min-h-[calc(100vh-0.75rem)] bg-paper">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:bg-accent focus:px-4 focus:py-2 focus:text-sm focus:text-on-accent"
      >
        Skip to content
      </a>
      <ScrollToTop />
      <Header />
      <main id="main" tabIndex={-1} className="focus:outline-none mx-auto w-full max-w-[60rem] flex-1 px-4 pt-10 pb-16 sm:px-12">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/c/:id" element={<CheckPage />} />
          <Route path="/how-it-works" element={<HowItWorks />} />
          <Route path="/benchmark" element={<Benchmark />} />
          <Route path="/developers" element={<Developers />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="/login" element={<Login />} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route path="/account" element={<Account />} />
          <Route path="/pricing" element={<Pricing />} />
          <Route path="/checkout" element={<Checkout />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <Footer />
    </div>
  );
}

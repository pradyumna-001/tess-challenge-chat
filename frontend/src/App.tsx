import { useEffect } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { getToken } from "./api/client";
import Login from "./pages/Login";
import ProtectedRoute from "./routes/ProtectedRoute";

const queryClient = new QueryClient();

function App() {
  // Listen for 401s from the API client and redirect to login.
  useEffect(() => {
    const onUnauthorized = () => {
      window.location.href = "/login";
    };
    window.addEventListener("auth:unauthorized", onUnauthorized);
    return () =>
      window.removeEventListener("auth:unauthorized", onUnauthorized);
  }, []);

  const token = getToken();

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="/"
            element={
              token
                ? <Navigate to="/chat" replace={true} />
                : <Navigate to="/login" replace={true} />
            }
          />
          <Route
            path="/chat/*"
            element={
              <ProtectedRoute>
                <div style={{ padding: "2rem" }}>
                  <h1>Chat (placeholder)</h1>
                  <p>SSE streaming e mensagens serão implementados em M2-07.</p>
                </div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;

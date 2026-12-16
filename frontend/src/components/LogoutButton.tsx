import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { clearToken } from "../api/client";

export default function LogoutButton() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  function handleLogout() {
    clearToken();
    queryClient.clear();
    navigate("/login", { replace: true });
  }

  return (
    <button type="button" onClick={handleLogout} className="btn btn--ghost">
      Sair
    </button>
  );
}
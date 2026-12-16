import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { FileUpload } from "../../src/components/FileUpload";

// Mock the API client: keep real isAllowedFile, fake uploadFile.
vi.mock("../../src/api/client", async (importActual) => {
  const actual = await importActual<typeof import("../../src/api/client")>();
  return {
    ...actual,
    uploadFile: vi.fn().mockResolvedValue({
      id: "file-1",
      filename: "imagem.png",
      contentType: "image/png",
      sizeBytes: 1234,
      base64: "data:image/png;base64,abc",
      previewUrl: "http://localhost/file-1",
    }),
  };
});

import { uploadFile } from "../../src/api/client";

const mockedUploadFile = uploadFile as ReturnType<typeof vi.fn>;

function imageFile() {
  return new File(["fake-image-bytes"], "imagem.png", { type: "image/png" });
}

function textFile() {
  return new File(["fake-text"], "notas.txt", { type: "text/plain" });
}

describe("FileUpload", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedUploadFile.mockClear();
  });

  it("renders attach trigger and dropzone hint", () => {
    render(<FileUpload onFileReady={vi.fn()} />);

    expect(
      screen.getByRole("button", { name: /anexar imagem ou pdf/i })
    ).toBeInTheDocument();
    expect(screen.getByText(/selecionar/i)).toBeInTheDocument();
  });

  it("calls onFileReady with the uploaded result when a valid image is selected", async () => {
    const onFileReady = vi.fn();
    render(<FileUpload onFileReady={onFileReady} />);

    const input = document.querySelector<HTMLInputElement>("input[type='file']");
    expect(input).not.toBeNull();

    fireEvent.change(input!, { target: { files: [imageFile()] } });

    expect(mockedUploadFile).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => {
      expect(onFileReady).toHaveBeenCalledWith(
        expect.objectContaining({ filename: "imagem.png", contentType: "image/png" })
      );
    });
  });

  it("shows a validation error and does not call onFileReady for unsupported type", () => {
    const onFileReady = vi.fn();
    render(<FileUpload onFileReady={onFileReady} />);

    const input = document.querySelector<HTMLInputElement>("input[type='file']");
    fireEvent.change(input!, { target: { files: [textFile()] } });

    expect(mockedUploadFile).not.toHaveBeenCalled();
    expect(onFileReady).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText(/tipo de arquivo não suportado/i)).toBeInTheDocument();
  });

  it("disables the trigger while streaming", () => {
    render(<FileUpload onFileReady={vi.fn()} isStreaming={true} />);

    expect(
      screen.getByRole("button", { name: /anexar imagem ou pdf/i })
    ).toBeDisabled();
  });
});

import { render, screen } from "@testing-library/react";

import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";

describe("UI foundation components", () => {
  it("renders PageHeader title and description", () => {
    render(
      <PageHeader
        title="Platform Overview"
        description="Enterprise ERP + CRM shell"
        actions={<Button>Action</Button>}
      />
    );

    expect(
      screen.getByRole("heading", { name: "Platform Overview" })
    ).toBeInTheDocument();
    expect(screen.getByText("Enterprise ERP + CRM shell")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Action" })).toBeInTheDocument();
  });
});

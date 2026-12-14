import { describe, it, expect } from "vitest"
import { nextActionTargets, NEXT_ACTION_OWNER, type NextActionInput } from "@paddock/utils"

describe("nextActionTargets", () => {
  it("reception -> initial_survey", () => {
    const o = { status: "reception", allowed_transitions: ["initial_survey", "cancelled"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["initial_survey"])
  })
  it("initial_survey -> budget (avanço, não volta)", () => {
    const o = { status: "initial_survey", allowed_transitions: ["budget", "cancelled"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["budget"])
  })
  it("budget -> waiting_auth", () => {
    const o = { status: "budget", allowed_transitions: ["waiting_parts", "repair", "waiting_auth"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["waiting_auth"])
  })
  it("authorized com peça pendente -> waiting_parts", () => {
    const o = {
      status: "authorized",
      allowed_transitions: ["waiting_parts", "repair"],
      parts: [{ status_peca: "aguardando_seguradora" }],
    } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["waiting_parts"])
  })
  it("authorized com peças recebidas -> repair", () => {
    const o = {
      status: "authorized",
      allowed_transitions: ["waiting_parts", "repair"],
      parts: [{ status_peca: "recebida" }],
    } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["repair"])
  })
  it("repair oferece todos menos budget", () => {
    const o = { status: "repair", allowed_transitions: ["mechanic", "bodywork", "polishing", "budget"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["mechanic", "bodywork", "polishing"])
  })
  it("washing -> final_survey", () => {
    const o = { status: "washing", allowed_transitions: ["final_survey", "budget"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual(["final_survey"])
  })
  it("respeita allowed_transitions do servidor", () => {
    const o = { status: "initial_survey", allowed_transitions: ["waiting_auth"] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual([])
  })
  it("delivered não tem próxima ação", () => {
    const o = { status: "delivered", allowed_transitions: [] } satisfies NextActionInput
    expect(nextActionTargets(o)).toEqual([])
    expect(NEXT_ACTION_OWNER.delivered).toBeNull()
  })
  it("responsáveis", () => {
    expect(NEXT_ACTION_OWNER.reception).toBe("Consultor")
    expect(NEXT_ACTION_OWNER.waiting_parts).toBe("Compras / almoxarifado")
  })
})

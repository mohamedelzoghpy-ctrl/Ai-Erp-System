import { pushPendingOrders } from "../sync";

const mockPost = jest.fn();
const mockAck = jest.fn();
const mockPending = [{ client_ref: "ref1", payload: '{"client_ref":"ref1","total":23}' }];
jest.mock("../api", () => ({ api: { post: (...args: unknown[]) => mockPost(...args) } }));
jest.mock("../db", () => ({
  listPendingOrders: () => mockPending,
  acknowledgeOrder: (...args: unknown[]) => mockAck(...args),
}));

beforeEach(() => jest.clearAllMocks());

test("offline retry keeps the same reference and acknowledges a duplicate once", async () => {
  mockPost.mockRejectedValueOnce(new Error("offline"));
  expect((await pushPendingOrders()).failed).toBe(1);
  expect(mockAck).not.toHaveBeenCalled();
  mockPost.mockResolvedValueOnce({ results: [{ client_ref: "ref1", status: "duplicate", order_id: 91 }] });
  expect((await pushPendingOrders()).pushed).toBe(1);
  expect(mockPost.mock.calls[0]).toEqual(mockPost.mock.calls[1]);
  expect(mockAck).toHaveBeenCalledTimes(1);
  expect(mockAck).toHaveBeenCalledWith(91, "ref1", "23");
});

test("unknown references and missing order IDs never consume queued orders", async () => {
  mockPost.mockResolvedValueOnce({ results: [
    { client_ref: "other", status: "created", order_id: 1 },
    { client_ref: "ref1", status: "created", order_id: null },
  ] });
  expect((await pushPendingOrders()).failed).toBe(1);
  expect(mockAck).not.toHaveBeenCalled();
});

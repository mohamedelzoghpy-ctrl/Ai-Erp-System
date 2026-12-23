import { pushPendingCrm, pullBootstrap } from "../sync";

const mockPost = jest.fn();
const mockGet = jest.fn();
const mockRemove = jest.fn();
const mockRemoveActivity = jest.fn();
const mockStages = jest.fn();
const mockActivities = jest.fn();
const mockStock = jest.fn();
const mockPrices = jest.fn();
const mockMeta = jest.fn();
jest.mock("../api", () => ({api: {
  post: (...args: unknown[]) => mockPost(...args),
  get: (...args: unknown[]) => mockGet(...args),
}}));
jest.mock("../db", () => ({
  getMeta: () => null, setMeta: (...args: unknown[]) => mockMeta(...args),
  upsertProducts: jest.fn(), upsertCustomers: jest.fn(), upsertLeads: jest.fn(),
  replaceStock: (...args: unknown[]) => mockStock(...args),
  replacePriceListItems: (...args: unknown[]) => mockPrices(...args),
  listPendingCrmStages: () => mockStages(),
  listPendingCrmActivities: () => mockActivities(),
  removePendingCrmStage: (id: number) => mockRemove(id),
  removePendingCrmActivity: (ref: string) => mockRemoveActivity(ref),
}));
beforeEach(() => {
  jest.resetAllMocks();
  mockActivities.mockReturnValue([]);
  mockStages.mockReturnValue([]);
});

test("ordered stages: a failure retains that change and subsequent changes", async () => {
  mockStages.mockReturnValue(["new","qualified","won"].map((status,i)=>({id:i+4,lead_id:7,status})));
  mockPost.mockResolvedValueOnce({results:[{lead_id:7,ok:true,status:"new"}]})
    .mockResolvedValueOnce({results:[{lead_id:7,ok:false}]});
  const [first,second] = await Promise.all([pushPendingCrm(),pushPendingCrm()]);
  expect(first).toEqual(second);
  expect(first).toMatchObject({pushed:1,failed:2});
  expect(mockRemove.mock.calls).toEqual([[4]]);
  expect(mockPost).toHaveBeenCalledTimes(2);
});
test("unknown replies and conflicting final states retain the pending row", async () => {
  mockStages.mockReturnValue([{id:2,lead_id:7,status:"won"}]);
  mockPost.mockResolvedValue({results:[{lead_id:8,ok:true,status:"won"},{lead_id:7,ok:true,status:"lost"}]});
  expect((await pushPendingCrm()).failed).toBe(1);
  expect(mockRemove).not.toHaveBeenCalled();
});
test("large CRM queues batch; missing replies stay pending", async () => {
  mockActivities.mockReturnValue(Array.from({length:201},(_,i)=>({client_ref:String(i)})));
  mockPost.mockImplementation((_path,{activities})=>({results:activities.slice(1).map((a:any)=>({...a,ok:true,id:1}))}));
  expect(await pushPendingCrm()).toMatchObject({pushed:196,failed:5});
  expect(mockPost).toHaveBeenCalledTimes(5);
});
test("invalid snapshots do not advance cursor, empty snapshots reset stale data",async()=>{
  mockGet.mockResolvedValueOnce({stock:[]});
  await expect(pullBootstrap()).rejects.toThrow();
  expect(mockMeta).not.toHaveBeenCalled();
  mockGet.mockResolvedValueOnce({stock:[],products:[],customers:[],price_lists:[],crm_leads:[],
    default_warehouse_id:null,server_time:"2026-12-23T00:00:00Z"});
  await pullBootstrap();
  expect(mockStock).toHaveBeenCalledWith([],null);
  expect(mockPrices).toHaveBeenCalledWith([]);
});

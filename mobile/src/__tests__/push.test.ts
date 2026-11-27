/** تسجيل جهاز الإشعارات: صامت على المحاكي · صامت بلا أذونات · يسجل عند توفر التوكن ·
 *  يعود لتوكن Expo عند فشل FCM · لا يرمي أبدًا (الإشعارات اختيارية). */

jest.mock("react-native", () => ({
  Platform: { OS: "android", select: (o: any) => o.android },
}));

const mockPost = jest.fn(async (..._args: any[]) => ({}));
jest.mock("../api", () => ({
  api: { post: (...args: any[]) => mockPost(...args) },
}));

// حالة الإشعارات القابلة للتغيير بين الاختبارات — البادئة mock تسمح بمرجعها من المصانع
const mockNotificationsState: {
  isDevice: boolean;
  permission: string;
  fcm: any;
  expo: any;
} = {
  isDevice: true,
  permission: "granted",
  fcm: { data: "fcm-token-123" },
  expo: { data: "expo-token-456" },
};

jest.mock("expo-device", () => ({
  __esModule: true,
  get isDevice() {
    return mockNotificationsState.isDevice;
  },
}));
jest.mock("expo-notifications", () => ({
  requestPermissionsAsync: jest.fn(async () => ({ status: mockNotificationsState.permission })),
  getDevicePushTokenAsync: jest.fn(async () => {
    if (mockNotificationsState.fcm === "throw") throw new Error("no fcm");
    return mockNotificationsState.fcm;
  }),
  getExpoPushTokenAsync: jest.fn(async () => {
    if (mockNotificationsState.expo === "throw") throw new Error("no expo");
    return mockNotificationsState.expo;
  }),
}));

import { registerDeviceToken } from "../push";

beforeEach(() => {
  mockPost.mockClear();
  mockNotificationsState.isDevice = true;
  mockNotificationsState.permission = "granted";
  mockNotificationsState.fcm = { data: "fcm-token-123" };
  mockNotificationsState.expo = { data: "expo-token-456" };
});

describe("registerDeviceToken", () => {
  test("المحاكي: لا تسجيل ولا طلب أذونات", async () => {
    mockNotificationsState.isDevice = false;
    await registerDeviceToken();
    expect(mockPost).not.toHaveBeenCalled();
    const { requestPermissionsAsync } = require("expo-notifications");
    expect(requestPermissionsAsync).not.toHaveBeenCalled();
  });

  test("أذونات مرفوضة: لا تسجيل", async () => {
    mockNotificationsState.permission = "denied";
    await registerDeviceToken();
    expect(mockPost).not.toHaveBeenCalled();
  });

  test("جهاز حقيقي بأذونات وتوكن FCM: يسجل على /reps/me/devices", async () => {
    await registerDeviceToken();
    expect(mockPost).toHaveBeenCalledWith("/reps/me/devices", {
      fcm_token: "fcm-token-123",
      platform: "android",
    });
  });

  test("فشل FCM: يرجع لتوكن Expo", async () => {
    mockNotificationsState.fcm = "throw";
    await registerDeviceToken();
    expect(mockPost).toHaveBeenCalledWith("/reps/me/devices", {
      fcm_token: "expo-token-456",
      platform: "android",
    });
  });

  test("فشل المصدرين: لا تسجيل ولا استثناء يتسرب", async () => {
    mockNotificationsState.fcm = "throw";
    mockNotificationsState.expo = "throw";
    await expect(registerDeviceToken()).resolves.toBeUndefined();
    expect(mockPost).not.toHaveBeenCalled();
  });
});

package fixture.app;

import fixture.lib.Greeting;

public final class App {
  private App() {
  }

  public static String message() {
    return Greeting.text();
  }
}

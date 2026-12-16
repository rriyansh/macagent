// Mark the prototype as disconnected rather than implying an armed live session.
public enum ShellStatus {
    public static let menuTitle = "Skydive"
    public static let summary = "Preview only · no runtime connected"
    public static let description = """
        This menu bar shell does not connect to the agent, capture the screen,         access the microphone, send input, or read credentials.
        """
}
